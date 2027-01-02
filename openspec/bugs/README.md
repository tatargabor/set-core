# Bug register — defects that are not a task in any open change

Every defect **anybody reports — the user, a session, a peer agent — that does not
belong in an open change as a task** is written down here, at the moment it is
reported. Rule stated by the user on 2026-08-19, and the reason is the one that
matters: a session runs out, and a defect that lived only in the conversation
goes with it.

## The line this draws

| where it goes | what it is |
|---|---|
| `tasks.md` of an open change | in scope for that change — it is a task, not a register entry |
| **here** | anything else: found while doing something else, outside the change, or with no change yet |
| a direct commit | a measured defect fix that changes no contract — fix it, then close the entry here |

An entry leaving here becomes either a task in a change or a commit. It does not
become a memory: memory is what is true in every session, and a defect is not.

## Why this exists, measured the day it was written

Three losses on 2026-08-19 alone, all of the same shape:

- A finding from a screen review — *"the agent grid uses the top third and leaves
  the rest black … roughly 60 % of a 1900×1100 viewport is empty"* — was handed to
  another agent, never done, never marked as not done, and resurfaced only because
  that agent volunteered it at handover. The user had also asked for it twice, in
  their own words, and both askings had gone the same way.
- A missing control was reported over the agent channel by a session that then
  closed. Nothing but a chat message held it.
- A comment in `fleetCardStyle.ts` promised a minimum height the code did not
  have. Nobody was wrong on purpose; the claim simply outlived its truth.

## The two conditions that decide whether this rots

1. **Every entry names how it was MEASURED and how you would know it is fixed.**
   Without both, the register becomes a pile nobody can act on, which is the same
   as not having it. "It looks wrong" is a report; a command and its output is an
   entry.
2. **Entries are CLOSED with evidence, never deleted.** A removed entry and one
   that was never written look identical from the outside. Closing means a commit
   sha (or a change name) on the line, and the entry stays.
3. **The number is allocated by MEASURING the file, never by memory.** Measured
   2026-08-19: one session issued `B-9` and `B-10` twice, four commits apart
   (`bf33e28e`, then `a2006254`), so one handle named two different defects and
   *"B-9 is closed"* stopped being an answerable statement. Before writing an
   entry: `grep -oE '^### B-[0-9]+' openspec/bugs/README.md | sort -t- -k2 -n | tail -1`.
   The second pair was renumbered to **B-14** and **B-15**; the first pair keeps
   its numbers because an open change already cites `B-10`
   (`openspec/changes/agent-goal-and-lifecycle/tasks.md:138`).

Also binding here: [External Project Confidentiality](../../CLAUDE.md). A defect
found while looking at a consumer's data is described by its shape, never by the
consumer's name, path, or content.

## Entry format

```markdown

### B-<n> — <one line, the defect, not the symptom>
- **state:** open | closed (`<sha>`) | not-a-defect (why)
- **reported:** <date> by <user | this session | peer agent>, <how>
- **measured:** the command and its output, or a `file:line`
- **fixed when:** the check that would go from red to green
```

---

## Open

### B-476 — `test_b429_agy_statusline_creates_idle_record_for_resumed_session` fails on one of the heavy-run hosts
- **state:** open, cause not looked for.
- **reported:** 2027-01-02 by this session.
- **measured:** failed once, in the one run of that evening that the runner gave to `box2host` (docker); passed in every run on `itldev1` before and after it, with the same test file.
- **fail direction:** loud, a false alarm on a run that happens to land there.
- **fixed when:** the test passes on `box2host`, or the entry names what that host lacks.

### B-475 — a worker that waits at the folder-trust prompt is not reported to the agent that started it
- **state:** fixed 2027-01-02 (this entry's commit; change `silent-worker-notice`). Not yet seen live: the owner approved the one parked worker before the code ran.
- **reported:** 2027-01-02 by a peer project's session as "stalled on startup, no conversation".
- **measured:** the worker stood at "Do you trust the contents of this project?". The automatic approval refused it, correctly: `skipping … (worktree config diverges at .mcp.json)`, because the worktree holds an `.mcp.json` that the main checkout does not. `/api/fleet/agents` had `waiting_for: trust prompt`, but `set-fleet-start` had returned success and `silent_worker.silent` asks for a `quiet` row, which a row at a prompt is not. The requester guessed for 12 minutes, then did the work itself.
- **fail direction:** silent towards the one who waits for the result.
- **fixed when:** the requester gets one line that names the worker, the prompt and the reason the automatic approval refused it. `test_a_worker_at_the_trust_question_*` and the tests after it in `test_fleet_silent_worker.py`.

### B-474 — an agent that calls `invoke_subagent` is told that it was superseded, and stops
- **state:** fixed 2027-01-02 (this entry's commit).
- **reported:** 2027-01-02 by a peer project's session, with the two conversation ids.
- **measured:** a native subagent runs in its parent's process, so B-467's nearest-`agy` walk finds the parent. `find_clear_predecessor` read the subagent's SessionStart (same PID, same folder, other id) as a `/clear`; the parent's next step got the STOP text. A probe hook on agy 1.6.4 showed `rootConversationId` in every payload: the parent's id for a subagent, the conversation's own id at a fresh start and after a real `/clear`. The summary database has the parent too, but not yet at SessionStart.
- **fail direction:** silent, and it looks like obedience. The subagent also took the parent's mandate and bus seat.
- **not covered:** a question or a permission prompt of the subagent itself is not shown as waiting on the parent's row, which reads busy. Whether the runtime marks the subagent's row then is not measured.
- **fixed when:** `test_b474_*`: a subagent leaves the record, the mandate and the seat alone, a parent that waits for it reads as busy (`set-fleet-owner-restart` included), and a real `/clear` still supersedes. Live: a real parent and subagent ran to the end with no STOP text. A killed process leaves its subagent's row at RUNNING, so only rows changed since the process started count.

### B-473 — the bus reports a wake for an `agy` window that nothing can ring
- **state:** fixed on the bus's side 2027-01-01 (`set-agent-comm` `0dd9bc6`: such a seat is in `notRung` as "NOT WOKEN"). On our side the fleet can wake the worker itself, two minutes after an entry addressed to it (change `silent-worker-notice`), but that is part of the parked-worker wake, which is `off` on the owner's machine since 2026-12-07 (B-352). Turning it on is the owner's decision; until then the sender is told and nobody is woken.
- **reported:** 2027-01-01 by a peer project's session, over the bus, on the owner's instruction.
- **measured:** a REQUEST `--to` an idle `agy` worker answered `wakes: [...]` with its seat in it; the worker took no turn in the next two minutes. The seat has `session: null` and no inbox socket, and the bus says nothing about a seat without one.
- **fail direction:** reassuring: the sender believes the worker was woken.
- **fixed when:** such a send names the seat as not rung, and the fleet's log shows the wake of an idle `agy` worker after an addressed entry.

### B-472 — a worker that stops with its mandate open tells nobody
- **state:** in change `silent-worker-notice`.
- **reported:** 2027-01-01 by a peer project's session, over the bus, on the owner's instruction.
- **measured:** the worker's last entry is from 20:53, its mandate was open, and its requester learned of it at 23:34, from the owner. Why it stopped is B-467.
- **fail direction:** silent.
- **fixed when:** the web service's log shows the requester of a silent worker being told.

### B-471 — `set-fleet-ask` rejects the request text when an option stands before it
- **state:** fixed 2027-01-01 (this entry's commit).
- **reported:** 2027-01-01 by this session; its own request was not sent.
- **measured:** `set-fleet-ask <project> --subject "s" "<text>"` ends in `unrecognized arguments: <text>`. argparse fills both optional positionals at the first one it meets.
- **fail direction:** loud.
- **fixed when:** `test_options_may_stand_between_the_project_and_the_text`.

### B-470 — the checkout guard cuts a command inside its quotes and then checks none of it
- **state:** fixed 2027-01-01 (this entry's commit): the cut respects quotes, comments are dropped, and the text of `bash -c "…"` and of substitutions is read as commands. A part that cannot be read no longer cancels the check of the rest. Compared with what bash ran on 5287 random commands: none ran unseen; the old guard had left 4124 of them unchecked.
- **reported:** 2027-01-01 by a peer project's session, over the bus; three of its workers had named it in their last message.
- **measured:** a multi-line `ssh host "…"`, `git log --format="%h | %s"`, a two-line commit message or an apostrophe in a comment: each was cut at the newline, `|` or `;` inside the quotes, `shlex` refused the halves, and the guard let the whole command through with a note.
- **fail direction:** open. A `git add -A` after such a word was not refused.
- **fixed when:** `test_a_sweep_after_a_quoted_separator_is_still_refused` and its neighbours.

### B-469 — an `agy` agent in a project without the bus hooks has no session on the bus
- **state:** fixed 2027-01-01 (`365e8870`, `6a8e4cc9`; bus client `0dd9bc6`): `set-fleet-mandate done` and `set-fleet-ask` find the seat without a session by its folder or name. So does the wake of an asker whose request was answered: two `agy` askers had been recorded as gone while they ran. The cause was in the bus client, which read only `CLAUDE_CODE_SESSION_ID`; fixed there the same day (`0dd9bc6`, from our `agy-sessions` record). Seen live 2027-01-02: an `agy` requester appeared on the bus with its session id after a `/clear`, and a worker that `done` had refused was woken by the answer and ended itself with `done` towards it. An `agy` window started before the fix keeps the old MCP server until it is restarted.
- **reported:** 2027-01-01 by two peer sessions, over the bus.
- **measured:** 8 of 8 live `agy` sessions of one project had no entry with their session id in the bus registry, only the bare folder name with `session: null`. So `done` was refused for a requester of that kind and its finished workers stayed open (none of the three reported as "done" had an ended mandate), `set-fleet-ask` said "no seat on the bus", and the parked-worker wake skipped them as `no-seat`.
- **fail direction:** loud to the agent, invisible to the person.
- **fixed when:** an `agy` session appears in the registry with its session id, also after a `/clear`, and a worker of an `agy` requester ends itself with `done`.

### B-468 — the auto-clear's `/handoff` counts as a person in an `agy` session
- **state:** fixed 2027-01-01 (this entry's commit). A mandate marked before the fix keeps its mark.
- **reported:** 2027-01-01 by this session, while measuring why finished workers stay open.
- **measured:** `operator_at` of two live mandates is the second of a bare `/handoff`. B-400 recognises Claude's `<command-name>` form; `agy` records the plain text.
- **fail direction:** keeps every such worker: the work sweep skips it for good.
- **fixed when:** `test_a_watcher_command_in_an_agy_transcript_is_not_a_person`.

### B-467 — a worker that runs `agy -p` is told that it was superseded, and stops
- **state:** fixed 2027-01-01 (this entry's commit). Live the same evening: the replacement worker ran the same calls, each got a record of its own, and the worker kept its session with nothing superseded.
- **reported:** 2027-01-01 by a peer project's session as "a worker went silent"; cause found by this session.
- **measured:** the worker ran about 20 `agy -p` picture calls. `_find_agy_pid` took the OUTERMOST `agy` ancestor, so each call wrote its session into the worker's record, and the worker's own went onto the superseded list. Its next step got "STOP: … was already superseded by /clear"; it cancelled its tasks and ended at 20:53. Its mandate had collected 23 session ids, and the prompt of a picture call was recorded as the operator.
- **fail direction:** silent, and it looks like obedience.
- **fixed when:** `test_b467_*`: a nested call leaves its caller's record, mandate and seat alone.

### B-466 — the commit gate charges a merge with everything the other branch had gained
- **state:** fixed 2027-01-01 (this entry's commit). While `MERGE_HEAD` exists, `--staged` counts only the lines and file names no parent holds, as the range scan does since B-460. A `MERGE_HEAD` that cannot be used refuses the commit. Found in the review and fixed with it: a failed `git diff --name-status` was read as "nothing is staged".
- **reported:** 2027-01-01 by a peer project's session, over the bus; it blocked a lane.
- **measured:** a lane merging `origin/main` with conflicts: 13 consumer-name findings from `set-leakscan --staged`, every one on a line `origin/main` already holds. The scan compared the index with `HEAD` alone.
- **fail direction:** loud, a false block. It pushes people towards `--no-verify`.
- **fixed when:** such a merge passes, and a token or private file typed into the merge itself is still found, in a conflicted file, a file only the other parent had, a binary one, a linked worktree and an octopus merge. Tests in `TestAMergeAddsOnlyWhatNoParentHolds`.

### B-465 — a run's temporary files stay on the host after it, so the host's disk fills up
- **state:** open. The host was cleaned by hand on 2027-01-01 and its `min_free_gb` raised to 10; neither stops the growth.
- **reported:** 2027-01-01 by three peer sessions over the bus, after heavy runs failed there with ENOSPC.
- **measured:** `find /tmp` on the rented host: 547 781 top-level entries, 530 587 of them with nothing newer than a day, 42.6 GB, in 656 name groups, nearly all `mkdtemp` leftovers of tests. The runner exports no `TMPDIR` (`grouped_command` in `lib/set_orch/heavy_runs.py`), so nothing ties such a file to the run that made it. Beside them 263 project copies of worktrees that are gone here, 84 GB: only 30 copies had a record (`synced/`), and without one neither `sweep_gone_copies` nor `make_room` touches a copy.
- **careful:** 72 of those copies hold content git does not know; they were kept. A run's temporary folder needs a short path: a unix socket path is limited to about 104 bytes.
- **fail direction:** loud but misleading: a full disk shows up as failing tests of whichever project runs next.
- **fixed when:** a run gets its own `TMPDIR`, removed when it ends, when it is stopped, and by the next run's sweep when the runner was killed; a copy with no record whose tree is gone and whose content git holds is removed too; `--status` prints each host's free space. Each held by a test.

### B-464 — a command that only reads another session's handoff arms the reader with it
- **state:** closed 2027-01-01. Fixed upstream (`set-claude-handoff` `b53df53`), in this tree (`b181050b`) and deployed the same day to 43 projects with `set_orch.auto_clear_deploy`: `grep` and `cat` of a fresh sheet arm nothing, a redirect onto one does. Three projects are skipped by their own registry entry (two opted out, one archived).
- **reported:** 2026-12-31 by a peer project's session, over the bus (engagement `e-f2a2cb1fcdb1`).
- **measured:** `bashHandoffTarget()` in `templates/handoff-arm.mjs` accepts any handoff path a Bash command names when the file changed in the last 15 s, whoever changed it. Reproduced 2027-01-01 on a scratch file: `grep -n foo <fresh sheet>` and `cat <fresh sheet>` both return the sheet. In the reported case the reader was cleared four minutes later, and its successor was given a live session's thread as its own, stopped that session's test run and wrote into its worktree.
- **fail direction:** permissive: a session is cleared on work it never handed over, and two sessions then act on one thread.
- **fixed when:** a `grep` or `cat` of a fresh handoff arms nothing, a redirect, `tee`, `sed -i`, `mv` or `cp` onto one still does, and a handoff last written by another live session is never armed; held by tests upstream.

### B-463 — three start tests read the harness from the machine they run on, so they fail here and pass on the rented host
- **state:** fixed 2026-12-31 (this entry's commit), in the tests. No product defect.
- **reported:** 2026-12-31 by this session; a run the runner kept on this machine after ten minutes of waiting was red, the same tests on the rented host were green.
- **measured:** `test_an_owner_that_refuses_is_409_not_503` (`test_fleet_api.py`), `test_starting_in_a_worktree_asks_the_owner_for_that_directory` and `test_starting_in_the_root_still_works` (`test_fleet_start_location.py`) answered 503 "cannot launch harness 'agy'". `routable_machine` pins the route, which ends on `agy`, but `_resolved_harness_for` reads the machine's own `providers.json`: where it declares `agy`, the tests' fake owner is refused for not carrying a harness.
- **fail direction:** loud, a false alarm, and only on some machines.
- **fixed when:** the three tests pass on a machine that declares `agy` and on one that does not.

### B-462 — the fleet lists every folder the message bus ever saw, removed worktrees included
- **state:** fixed 2026-12-31 (this entry's commit). Reported to this repository as fleet engagement `e-d37ebdb50377`.
- **reported:** 2026-12-30 by a peer project, from the owner's screenshot: he read the rows as leftover worktrees that take disk space.
- **measured:** `GET /api/fleet/agents` on 2026-12-31: 398 projects, 271 with no folder on disk, 270 of them named by the message bus registry alone, which never forgets a seat. The same listing with the fix: 128. The hourly removal of merged worktrees (B-377) would have added a row for each tree it removes.
- **fail direction:** a false value: a row stands for something that does not exist.
- **fixed when:** a project only the bus registry names is not listed once its folder is gone, while a registered project and one with a live process stay. Three tests in `tests/unit/test_fleet_discovery.py`.

### B-461 — a work agent started from outside the fleet cannot end itself: its requester is recorded as `claude:<id>`, which is no bus seat
- **state:** fixed 2026-12-31 (this entry's commit). Reported to this repository as fleet engagement `e-c3cb76e32628`. Same family as B-402, which fixed the label form.
- **reported:** 2026-12-31 by a peer project whose finished agent was refused twice.
- **measured:** `set-fleet-mandate done` answered "not done: the line did not reach claude:<id>", although the seat `<project>#<id>` was live. Of 1139 stored mandates 10 carry such a requester; with the fix 5 of them resolve to a seat, the other 5 name sessions the bus has no seat for and are still refused.
- **fail direction:** loud to the agent, invisible to the person: the finished agent stays open, and its open mandate also keeps its worktree.
- **fixed when:** a requester recorded by its runtime id is told at its seat, live, cleared or ended, and never at the seat of somebody who was given the same label. Tests in `tests/unit/test_fleet_requester.py`.

### B-460 — the leak scan of a lane that merged `main` reports everything that merge brought in as newly published
- **state:** fixed 2026-12-31 (this entry's commit): a merge commit counts only the lines and file names that are new to every one of its parents (`history_added_lines`, `history_added_names`). On a private remote the findings were advisory; on a public one they would have blocked the first push of every lane that merged `main`.
- **reported:** 2026-12-31 by this session, pushing lanes that existed only on this machine.
- **measured:** `set-leakscan --range origin/main..HEAD --json` in a lane with merge commits: 80 findings, of which 77 (price, deny-term, consumer-name) stand on lines `git show origin/main:<file>` already holds. The history pass runs `git log -p -m` over the range (`bin/set-leakscan`, `diff_added_lines(... command=("log", "-p", "-m", "--format="))`), and `-m` compares a merge with each parent, so against the lane's own parent the whole of `main` is added.
- **fail direction:** loud, not silent: a true finding sits among dozens of false ones and is read past.
- **fixed when:** a lane that merged `main` and adds nothing sensitive scans with no finding, while a secret typed only into the merge commit itself, and one added and removed inside the range, are both still found. Three tests in `tests/unit/test_leakscan.py`.

### B-459 — a session restored after the Claude login changed waits at an account question nobody sees, and a line typed into it answers "Exit"
- **state:** open, narrowed 2026-12-31. `owner_type` now refuses a terminal whose session record says `waiting`, and both it and `owner_interrupt` refuse a dialog whose footer says "esc to exit"; nothing is typed and the caller is told. The listing already shows such a session as asking, because the runtime's record says `waiting`. **Still open:** take-over and leave are not offered as answers on the screen, so a person answers in the terminal, and `restore` still reports `started` without naming the question.
- **reported:** 2026-12-31 by this session, restoring three fleet agents after a reboot at the owner's word.
- **measured:** `POST /api/fleet/roster/<project>/restore` answered `started`, `complete: true` for all three. `OwnerClient().tail(<label>)` then showed Claude Code's own dialog, "This session belongs to another account", with `Exit Claude Code` preselected, then `Change login`, `Copy to <account> and continue`, `Continue, and don't ask again`. `takeover.owner_type` typed a line and Enter: all three processes ended (`ps -p` empty) and the caller was told nothing. With the cursor moved to `Copy`, a second question follows ("shares its history … with that account"), with `Go Back` preselected. After `Continue` the session runs under a NEW session id, and `~/.claude/sessions/<pid>.json` says `waiting` at both questions, `idle` after them.
- **fail direction:** silent. The restore reports success while the agent does nothing, and the first message sent to it ends it.
- **fixed when:** a restored agent standing at this question is listed as asking (like the folder-trust prompt, B-451, `trust_prompt.py`), with take-over and leave as its answers, and `owner_type` refuses a terminal whose session record is not at a free prompt. Both held by tests on the captured screens.

### B-458 — `set-agent-owner` spun at 100% CPU for 55+ min in `provider_record._load` `<dictcomp>` (first captured `B-306` stack), while `_do_list` synchronously re-parses `fleet-providers.json` per agent and `auto_answer.agent_off` fails open on `OwnerUnavailable`
- **state:** open
- **reported:** 2026-12-31 01:05 by this session during live fleet monitoring (triggered by repeated `OwnerUnavailable` warnings in `auto-answer.log` at `00:13`, `00:14`, `00:29`, `00:34`, `00:58`).
- **measured:** `set-agent-owner` (PID `2650731`, running since `2026-12-30 00:10:43 CET`) froze its asyncio event loop on `2026-12-31 00:11:38 CET` (`faulthandler` `Timeout (0:01:00)!`) with `Recv-Q=101/100` on `/run/user/1000/set-agent-owner.sock`, `BlockingIOError: [Errno 11] Resource temporarily unavailable` on `OwnerClient().list_agents()`, `/api/fleet/agents` reporting `owner_reachable: false`, and main thread spinning at 100% CPU (`TIME 01:20:52 → 01:20:54` over 2 s). Both the `00:11:38` stall dump and a `kill -USR1` dump 55 min later (`01:06:06`) captured the exact same stack: `lib/set_orch/fleet/ownerd.py:1110 _serve_client` → `ownerd.py:562 dispatch` → `ownerd.py:640 _do_list` → `lib/set_orch/fleet/provider_record.py:152 get` → `provider_record.py:88 _load` → `provider_record.py:89 <dictcomp>` (nested comprehension over `raw["agents"]` and constant `ENTRY_FIELDS`). A fresh Python process running `provider_record._load` on the same 277 KB `fleet-providers.json` (`713` entries) finished in `0.0015 s`, pointing to in-process CPython dict/memory corruption (likely `B-309` hardware/RAM recurrence) or a C-level infinite loop inside that single `_load` call. Two real software defects sit on the same path: (1) `ownerd.py:625-647` (`_do_list`) calls `provider_record.get(a.unit)` once per held agent synchronously on the event loop, re-reading and parsing the entire 277 KB JSON file ~30× per `list` RPC instead of loading once (or caching by `mtime`/`size`); (2) `lib/set_orch/fleet/auto_answer.py:315-320` (`agent_off`) catches `OwnerUnavailable` and returns `None`, failing open on `label:` opt-outs while the owner is unreachable.
- **fail direction:** owner outage (`owner_reachable: false`, new starts/attaches blocked, pty readers stalled until restart via `set-fleet-owner-restart`) plus fail-open on per-label auto-answer opt-outs.
- **fixed when:** (1) `_do_list` loads `fleet-providers.json` once per `list` call (or caches by stat) rather than N times synchronously per RPC, held by a unit test in `tests/unit/test_fleet_ownerd.py`; (2) `agent_off` fail-direction on `OwnerUnavailable` is decided and tested; (3) the host hardware/memory check (`B-309`) rules out in-process CPython memory corruption causing finite dict comprehensions to spin.

### B-457 — The dashboard's same-origin guard lets every page on the host's own loopback through, whatever its port
- **state:** open (the tailnet half is fixed with `fleet-copilot-voice` 6.2: away from the loopback, ports are compared too)
- **reported:** 2026-12-30 by `code-reviewer` for the tailnet address; the loopback half was found while fixing it.
- **measured:** `check_same_origin("http://localhost:4390", "localhost:7400")` in `lib/set_orch/api/media.py` returns `None` (allowed). A `set-copilot` wall is such a page: it serves project files on `/media` and loads scripts from a CDN. The exemption is needed as it stands, because the Vite dev server (`web/vite.config.ts`, string proxy target) sends the browser's `localhost:5173` origin with a rewritten `Host`.
- **fail direction:** fail-open — a script on any local port, opened in the host's own browser, can call `/api/fleet/*` and type into terminals.
- **fixed when:** two loopback names on different ports are refused unless the origin is the declared dev server, held by a unit test beside `test_same_origin_guard_rejects_cross_origin_requests`.

### B-456 — A restart of `set-web` kills a dictation that was started from the dashboard on the host's microphone
- **state:** open
- **reported:** 2026-12-30 by this session, before a restart.
- **measured:** a capture started with the terminal's mic button runs in `set-web`'s own cgroup (`/proc/<pid>/cgroup` ends in `/app.slice/set-web.service`), and `systemctl --user show set-web -p KillMode` says `control-group`, so stopping the unit signals the capture too. `--detach` gives it a new session, not a new cgroup. Read from the two settings, not tried on the running dictation. A meeting is not affected: its capture is started by the agent.
- **fail direction:** loss — the speech after the restart is not recorded, and the button simply goes back to idle.
- **fixed when:** `start_dictation` starts the capture outside the service's cgroup (e.g. `systemd-run --user --scope`), and a capture started from the dashboard is shown to survive `systemctl --user restart set-web`.

### B-455 — `disk-clean apply` fails closed on the whole machine whenever any repo's `list:` command exceeds `set-disk scan`'s 15 s `LIST_TIMEOUT_S`
- **state:** closed (2026-12-30, `set-disk scan --list-timeout S`; the machine's `disk-clean apply` asks for 120 s). Held by `test_b396_tracked_cache_keeps_non_utf8_tracked_files_and_apply_uses_longer_list_timeout`; measured live at load 25: `set-disk scan --json --list-timeout 120` ended after 142 s with `error: null`
- **reported:** 2026-12-30 by this session during a live disk-full (`2.6G` free) cleanup.
- **measured:** `B-396` lowered `LIST_TIMEOUT_S = 15` for `set-disk scan` (`lib/set_orch/disk_cleanup.py:43-44, 478, 594`) while keeping `APPLY_LIST_TIMEOUT_S = 120` for `set-disk apply` (`lib/set_orch/disk_cleanup.py:687`). However, the machine's `disk-clean apply` calls `set-disk scan --json` to fetch `declared` and `keep` contracts, and aborts (`apply deletes no path`) whenever `data["error"]` is non-empty. Measured live on 2026-12-30: `disk-clean apply auto` and `disk-clean apply a2 b2 b4 b5 b6 b7 b8` both exited with `nothing deleted: <project>: run-folders: 'list' command timed out after 15s (not measured)`, whereas calling `disk_cleanup.contracts(repos, list_timeout=APPLY_LIST_TIMEOUT_S)` completed cleanly in `32.7 s` with `error=None` (`declared=18, keep=1`).
- **fail direction:** total cleanup paralysis when the disk is at 100% — neither `apply auto` nor unrelated repos' approved `ASK` items can run through `disk-clean apply`.
- **fixed when:** `set-disk` exposes a contracts/scan path that honors `APPLY_LIST_TIMEOUT_S` (e.g. `set-disk scan --json --list-timeout 120` or `set-disk contracts --json`) and `disk-clean apply` uses it instead of the 15 s scan cap, held by unit tests in `tests/unit/test_disk_cleanup.py`.

### B-454 — `set-hook-agy-session` falsely flags a live `agy` parent conversation as superseded by `/clear` when it spawns an in-process subagent via `invoke_subagent`
- **state:** open
- **reported:** 2026-12-28 by a peer project session over the bus (regarding the `B-438` hook mitigation in `930e96b9`).
- **measured:** `lib/set_orch/fleet/agy_ecosystem.py:954-965` (`find_clear_predecessor` branch 2) treats any `SessionStart` with a different `sessionId` on the same live `agy` PID and `cwd` (within 24 h) as a fast `/clear` predecessor, and `bin/set-hook-agy-session:603-653` immediately appends the parent's `sessionId` to `supersededSessions` and overwrites `<pid>.json` with the child subagent's `sessionId`. When an `agy` coordinator invokes an in-process subagent via `invoke_subagent` (same PID, same `cwd`, new `conversationId`), the parent receives the `[set-core] STOP: conversation … was already superseded by /clear` `PreInvocation` message even though no `/clear` occurred.
- **fail direction:** false positive — overwrites the parent's `<pid>.json` session record with the child subagent and injects a stop-and-cancel instruction into a healthy active parent conversation.
- **fixed when:** `find_clear_predecessor` and `set-hook-agy-session` distinguish an in-process subagent `SessionStart` from a genuine `/clear` successor so spawning a child subagent neither overwrites the parent's `<pid>.json` nor adds the parent to `supersededSessions`, held by unit tests in `tests/unit/test_agy_session_hook.py`.

### B-453 — `fleet_copilot._ensure_terminal_ready` does not refuse working terminals, and partial `owner_type`/`owner_interrupt` write failures do not mark a draft standing
- **state:** open
- **reported:** 2026-12-28 by `code-reviewer` (Sonnet review, non-blocking suggestions).
- **measured:** (1) `lib/set_orch/api/fleet_copilot.py:79-116` (`_ensure_terminal_ready`) checks open dialogs, `drafts.stands`, and command prefixes, but does not check `state == "working"` / `runtime_status == "busy"`, so dictation stop or meeting start/stop can type into a working terminal where a dialog could open before `\r`; (2) `lib/set_orch/fleet/takeover.py:312-325` and `439-451` (`owner_interrupt`, `owner_type`) do not call `drafts.feed(label, payload)` when the payload write succeeds and the `\r` write raises `OwnerClientError`, leaving the half-submitted text untracked in `drafts`.
- **fail direction:** fail-open — a subsequent send or `\r` can collide with a dialog or with text left in the terminal after a partial PTY write.
- **fixed when:** (1) `_ensure_terminal_ready` refuses or queues while the agent is working (or documents the deliberate exception if parity with `/dd` is required), and (2) `owner_type` / `owner_interrupt` mark the draft standing on a failed `\r` write, held by unit tests in `tests/unit/test_fleet_copilot_voice.py` and `tests/unit/test_fleet_capture.py`.

### B-452 — `wake_decision` and `rewake_decision` in `takeover.py` do not check `drafts.stands` before typing a wake line
- **state:** open
- **reported:** 2026-12-28 by `code-reviewer` (Sonnet review of stale-draft clearing).
- **measured:** `lib/set_orch/fleet/takeover.py:424-431` (`wake_decision`) checks `attended_seconds(row) < OPERATOR_PRESENT_SECONDS` (120 s, which measures the last submitted turn or session age, not draft age) and `off_here`, and neither `wake_decision` nor `rewake_decision` checks `drafts.stands(label, last_prompt_submitted_at=row.get("last_prompt_submitted_at"))`, so any half-written unsent line (even typed a second ago, whenever the last submitted turn or session age is older than 2 minutes) can have a `[fleet]` wake line appended and submitted alongside it.
- **fail direction:** fail-open — submits a person's unsent draft together with a framework wake line.
- **fixed when:** `wake_decision` and `rewake_decision` defer (`busy` or `draft-open`) whenever `drafts.stands` is true for the target terminal, held by unit tests in `tests/unit/test_fleet_takeover.py`.

### B-451 — Agents blocked on a startup folder-trust prompt (`agy` / `claude`) appeared as silent `state=unknown` with zero Fleet alert or approval control
- **state:** open — fix committed (`2113ff1c` + opt-in worktree trust inheritance follow-up, 2026-12-28; sibling of `B-437`), awaiting live browser visual confirmation of the Fleet overlay and a live captured Claude Code startup folder-trust screen (`agy` is live-measured; `claude` pattern currently rests on a synthetic test screen and must be verified against a real capture before closing `B-451` for `claude`). Added `lib/set_orch/fleet/trust_prompt.py` (ANSI-stripped PTY tail detection + fail-closed `approve_trust_prompt` under `takeover.terminal_lock` + opt-in `fleet.auto_trust_worktrees` worktree trust inheritance verifying via `git -C <project_root> worktree list --porcelain -z` + bidirectional `.git` link + current-user ownership + recursive comparison of `.mcp.json`, `.claude/settings*.json`, `.claude/hooks/`, `.claude/skills/`, `.claude/agents/`, `.claude/commands/`, `.claude/plugins/`, `.gemini/`, `.agents/`, `.agent/`, `_agents/`, `_agent/` + same-harness parent trust, re-verified inside the lock and run periodically in `set-web`'s lifespan), wired into `fleet_agents`, `work_view` (`NEED`), `waiting.py` (`waiting-on-you`, surfacing `trust_unmeasured` on owner/tail errors), `POST /api/fleet/agents/{label}/trust-approve` (protected by `_FleetSameOriginMiddleware`), `desk.py:trusted_by_runtime(..., harness="agy")` for `~/.gemini/antigravity-cli/settings.json`, two zero-token operator-only 5-minute watchdog probes (`trust-prompt-park` and `unrelayed-need-input`, excluded from model triage and auto-dispatch, notifying Discord via `set-relay-discord notify`), and a collapsible floating Fleet folder-trust approval overlay (`Trust folder` / `Decline` / `Trust all`) in `web/src/pages/Fleet.tsx`.
- **reported:** 2026-12-28 by the user after noticing fleet token consumption dropped to zero while three parallel worktree lanes were running.
- **measured:** Three framework-started `agy` lanes in new worktree folders sat for 94 minutes at `Do you trust the contents of this project? > Yes, I trust this folder` (`Ctx: 0%`, 0 turns). Because `SessionStart` never ran, `fleet_agents` reported `state="unknown"`, `attention="unmeasured"`, `fleet/work` reported `quiet`, `waiting-on-you` reported `0`, and `desk.py:trusted_by_runtime` checked only `~/.claude.json`.
- **fail direction:** silent stalled agents — zero alerts, zero relay entries, zero approval path from Fleet.
- **fixed when:** (1) an `agy` or `claude` terminal standing on its startup folder-trust prompt (both live-measured) surfaces as `state="asking"`, `attention="prompt"`, `work_view=need`, in `waiting-on-you`, and via Discord watchdog alert, and can be approved/declined with one click from Fleet via `POST /api/fleet/agents/{label}/trust-approve` (failing closed with 409 if the prompt disappeared); (2) when `fleet.auto_trust_worktrees` is explicitly enabled, verified worktrees of already-trusted projects with matching runtime hook/MCP configs auto-approve cleanly while untrusted/stale/divergent folders remain blocked for operator review, held by `tests/unit/test_fleet_trust_prompt.py` and `web/tests/unit/fleetTrustApprove.test.tsx`.

### B-450 — `FleetTerminal` never reconnected its WebSocket after a `set-web` restart or network drop, leaving live terminals dead to keyboard input until manual browser refresh
- **state:** open — fix committed (2026-12-28), awaiting live browser visual confirmation of reconnect header + stacked update/nav notices. `FleetTerminal` in `web/src/components/FleetTerminal.tsx` now automatically reconnects dropped/unavailable WebSockets with backoff (`RECONNECT_DELAYS_MS`, resetting backoff only after 5 s of stable attach, stopping only on explicit server `event: "refused"`), resets xterm cleanly before replay on re-attach so output never duplicates, triggers immediate reconnect on `visibilitychange` (tab return), `online`, clicking, throttled typing into a disconnected terminal, or clicking `reconnect`, and `Fleet` checks `buildFreshness` on outage recovery / tab return to safely auto-reload when a new frontend bundle was deployed (guarded against reload loops and deferred while dirty editors, dictation, open dialogs, or unsent drafts in open/closed `FleetCapture`/`FleetInstruct`/text fields exist).
- **reported:** 2026-12-28 by the user (*"amikor bejövök a fleetbe, nem tudok beleírni a terminálba... nyomni kellett egy refresht a böngészőn, és utána tudtam beleírni"*).
- **measured:** `web/src/components/FleetTerminal.tsx:1019-1182` constructed `new WebSocket(terminalUrl(label))` once per mount with no reconnect on `ws.onclose` or `ws.onerror` (in fact `ws.onerror` locked `phase` to `refused`), while `term.onData` silently discarded keystrokes whenever `ws.readyState !== WebSocket.OPEN`. Every `set-web` restart (~15 s downtime while `set-agent-owner` keeps all PTYs alive) left every open terminal permanently un-typable until a full page reload.
- **fail direction:** silent dead terminal — the pane still showed the last screen and accepted clicks while silently dropping every keystroke.
- **fixed when:** a closed or temporarily unavailable terminal WebSocket automatically reconnects, resets the viewport before replaying, forwards keystrokes through the new socket, stops retrying on explicit `refused`, and `buildFreshness` triggers a loop-guarded safe reload when `/index.html` serves a new entry script, held by unit tests in `web/tests/unit/fleetTerminalReconnect.test.tsx` and `web/tests/unit/buildFreshness.test.ts`.

### B-449 — Permissive CORS (`allow_origins=["*"]`), unprotected `/api/{project}/*` / non-fleet WebSockets, and `require_same_origin` port/Host hardening
- **state:** open.
- **reported:** 2026-12-28 by Sonnet `code-reviewer` during the `B-448` review.
- **measured:** `lib/set_orch/server.py:270` configures `CORSMiddleware(allow_origins=["*"])`, allowing cross-origin browser pages to read GET responses (including agent transcripts and project files); mutating non-fleet routes (`POST /api/desktop/open`, `/api/projects`, `/api/usage/accounts/*`, `/api/{project}/*`) and non-fleet WebSockets (`/ws/{project}/stream`, chat WS) lack `Origin` checks; `lib/set_orch/api/media.py:check_same_origin` compares hostnames only (ignoring ports and without a `Host` allowlist against DNS rebinding); and `web/vite.config.ts` string proxy sets `changeOrigin: true`, which would rewrite `Host` to `localhost` if run via `pnpm dev --host` over LAN.
- **fail direction:** fail-open security boundary (cross-origin read on GET routes; cross-origin actions on non-fleet routes; same-host different-port / DNS rebinding bypass).
- **fixed when:** CORS allowlist replaces `allow_origins=["*"]`, non-fleet mutating routes and WebSockets enforce same-origin, `check_same_origin` validates port + allowed hosts (with explicit dev-server / Tailscale support verified live), and tests cover every case.

### B-448 — mutating `/api/fleet/*` routes and `/ws/fleet/*` WebSockets accepted cross-origin browser requests without same-origin enforcement
- **state:** closed (2026-12-28, this commit). `_FleetSameOriginMiddleware` in `lib/set_orch/server.py` now enforces `check_same_origin` across every mutating (`POST`/`PUT`/`DELETE`/`PATCH`) `/api/fleet/*` HTTP route (all fleet routers: `fleet.py`, `files.py`, `fleet_relay_teach.py`, `fleet_mandate.py`, `fleet_work_view.py`, `now.py`, `fleet_watchdog.py`, `fleet_threads.py`, `paste.py`, `fleet_capture.py`, `fleet_copilot.py`, returning HTTP 403) and every `/ws/fleet/*` WebSocket connection (closing with code 1008 before `accept()`), while preserving same-origin, localhost dev (`localhost`/`127.0.0.1`), safe `GET`/`HEAD`/`OPTIONS`, and headerless local CLI calls.
- **reported:** 2026-12-28 by this session during the post-`B-447` security follow-up audit, expanded to all sibling fleet routers and `/ws/fleet/agents/{label}/terminal` by Sonnet `code-reviewer`.
- **measured:** `lib/set_orch/server.py` configured permissive CORS (`allow_origins=["*"]`), while `/api/fleet/*` routers outside `fleet_capture.py`/`fleet_copilot.py` (including `POST /api/fleet/agents`, `/instruct`, `/stop`, `PUT /api/fleet/files/content`, `fleet_relay_teach`, `fleet_mandate`, `fleet_work_view`, `now`, `fleet_watchdog`, `fleet_threads`, `paste`) and `WS /ws/fleet/agents/{label}/terminal` never checked `Origin`, allowing any cross-origin page reaching localhost to start/instruct/stop agents, write files, answer prompts, or type directly into an agent PTY.
- **fail direction:** fail-open security boundary (cross-origin agent control / PTY injection / CSRF).
- **fixed when:** enumerating `create_app().routes` confirms every non-safe `/api/fleet/*` HTTP route returns HTTP 403 and every `/ws/fleet/*` WebSocket closes before `accept()` on a foreign `Origin` header, held by `test_mutating_fleet_routes_and_ws_reject_foreign_origin_b448` in `tests/unit/test_fleet_api.py`.

### B-447 — `/api/fleet/capture` and `/api/fleet/capture/send` accepted cross-origin browser requests without `require_same_origin`
- **state:** closed (2026-12-28, this commit). Both `POST /api/fleet/capture` and `POST /api/fleet/capture/send` in `lib/set_orch/api/fleet_capture.py` now call `require_same_origin(request)` (HTTP 403 on foreign `Origin`), matching `/api/soniox-key` and `/api/fleet/**/copilot/**`.
- **reported:** 2026-12-28 by Sonnet `code-reviewer` during review of the `fleet-capture` update.
- **measured:** `lib/set_orch/server.py` configures permissive CORS (`*`), and `lib/set_orch/api/fleet_capture.py` accepted `POST /api/fleet/capture/send` without checking the browser `Origin` header, allowing any cross-origin page able to reach localhost to inject text into framework-held terminals.
- **fail direction:** fail-open security boundary (cross-origin terminal injection / CSRF).
- **fixed when:** cross-origin `Origin` headers receive HTTP 403 on both `/api/fleet/capture` and `/api/fleet/capture/send`, held by `test_capture_routes_reject_foreign_origin` in `tests/unit/test_fleet_capture.py`.

### B-446 — `check_references` promoted `claimed_tier="likely"` guesses to `decided`/`found`, bypassing `likely_min`
- **state:** closed (2026-12-28, this commit). `check_references` in `lib/set_orch/fleet/auto_answer.py` now caps the evidence-derived tier by `answer.claimed_tier` (`_TIER_RANK`), so reference verification can only confirm or demote a claimed tier and never promote a `likely` inference (or `found` citation) above what the model judged.
- **reported:** 2026-12-28 by this session during live auto-answer monitoring.
- **measured:** `lib/set_orch/fleet/auto_answer.py:2125-2132` set `answer.tier` unconditionally from checked references (`operator`/decision → `decided`, other checked file → `found`) without consulting `answer.claimed_tier`. Across `~/.local/share/set-core/auto-answer/decisions.jsonl`, 355 of 415 `claimed_tier="likely"` rows (85.5 %) were promoted to `decided`/`found`; 77 were auto-written (72 below `likely_min=0.80`) and 36 were cancelled or disagreed with by the operator — including a live `ask` at `2026-12-28 15:44 CET` where the model judged `claimed_tier="likely"`, `confidence=0.55`, explicitly noting no recorded decision covered the action, yet was promoted to `decided` and auto-written because it attached a general operator turn and a decisions-file excerpt as background context.
- **fail direction:** fail-open: low-confidence `likely` inferences bypassed both `likely_min` gating and lead-session lookup (`_ask_the_lead`) whenever the model cited any verifiable background text.
- **fixed when:** `check_references` never promotes `likely` to `found`/`decided` or `found` to `decided`, keeps `ref.checked` intact for context display, and routes `likely` below `likely_min` to `below-bar`, held by `test_check_references_never_promotes_claimed_tier` in `tests/unit/test_auto_answer.py`.

### B-445 — `VoiceInput` overwrote `finalTextRef` on every Soniox `onPartialResult`, dropping every sentence before the last chunk
- **state:** closed (2026-12-28, this commit; awaiting user's live multi-sentence mic confirmation). Replaced `finalTextRef.current = finalText` with incremental per-client accumulation in `accumulateSonioxResult` (`web/src/components/VoiceInput.tsx`), flushed accumulated text on `onError`, stripped `<end>`/`<fin>` control tokens, keyed `VoiceInput` by call id in `FleetRelayBoard`, and held `onTranscript`/`onPartial` in refs.
- **reported:** 2026-12-28 by the user (*"diktálás mindig az utolsó mondat marad csak meg az előtte lévő elveszik"*).
- **measured:** inspected `web/node_modules/@soniox/speech-to-text-web/dist/speech-to-text-web.umd.cjs` (`_onWebSocketMessage` forwards each raw Soniox WebSocket frame directly to `onPartialResult`, where `is_final: true` tokens are per-chunk deltas) against `web/src/components/VoiceInput.tsx:76` (`if (finalText) { finalTextRef.current = finalText }`). Every newly finalized chunk replaced all earlier finalized text.
- **fail direction:** silent data loss: multi-sentence browser dictations lost every sentence prior to the last finalized chunk.
- **fixed when:** multiple consecutive `is_final` chunks accumulate in order without losing earlier sentences and ignore `<end>`/`<fin>` tokens, held by `VoiceInput Soniox multi-sentence accumulation` in `web/tests/unit/fleetCopilotVoice.test.tsx`.

### B-444 — `agy` Stop hook launches `KIND_AGY_STOP` continuation carriers even when `wait_detect` writes a `SELF` / `SKIPPED` verdict
- **state:** closed (2026-12-28, this commit). `_maybe_launch_agy_relay` in `bin/set-hook-agy-session` now checks `wait_detect.read_verdict(session_id)` for a matching `turn` key with `verdict == "DONE"` before launching the carrier (logging skips at INFO and errors at WARNING), and `run_agy_stop` in `lib/set_orch/fleet/relay_backfill.py` fails closed on missing, stale, or non-`DONE` verdicts and yields on `awaiting_clear`.
- **reported:** 2026-12-28 by this session, during live auto-answer monitoring after `local-auto-mode` and `auto-answer-corpus-narrowing` shipped.
- **measured:** in a 15-minute live window (`decisions.jsonl`, 13:35–13:50 CET), 10 of 30 continuation decisions were excluded continuations from `agy` sessions waiting on their own background scripts or subagents — turns where `wait_detect` had written `"verdict": "SELF"` for that turn, because `bin/set-hook-agy-session:_maybe_launch_agy_relay` launched `KIND_AGY_STOP` unconditionally and `lib/set_orch/fleet/relay_backfill.py:run_agy_stop` never checked `wait_detect.read_verdict` or `awaiting_clear`.
- **fail direction:** fail-open (noise / spam): `agy` turns waiting on their own background work or pending auto-clear were still pushed to the continuation suggester and Auto-Answer / relay channel.
- **fixed when:** `_maybe_launch_agy_relay` only launches when `wait_detect` wrote `"DONE"` for the exact turn key, `run_agy_stop` fails closed without a matching `"DONE"` verdict and returns `"awaiting-clear"` when auto-clear owns the turn, held by unit tests in `tests/unit/test_local_auto_mode.py` and `tests/unit/test_agy_harness.py`.

### B-443 — a source shown in a push-back can lose the line that reverses it in two rare Markdown shapes
- **state:** open.
- **reported:** 2026-12-28 by the closing verification of `auto-answer-corpus-narrowing`.
- **measured:** `passage_of` / `_headings` in `lib/set_orch/fleet/auto_answer.py`. (1) `- Never do this:`, a wrapped second line, then `---` with no blank line: the wrapped line is read as an underlined heading and the passage starts there. (2) A heading indented by two spaces, or one after a line that opens and closes triple backticks itself, is not seen. No underlined heading in this repository's documents has shape (1).
- **fail direction:** wrong context for the agent; it is told to read the source, and nothing is approved by it.
- **fixed when:** both inputs give a passage with "Never do this" and the indented heading in it, or none, held by `test_a_quote_is_shown_with_what_it_stands_under_or_not_at_all`.

### B-442 — the automatic wakes type into a terminal without asking whether a line stands half-written there
- **state:** open
- **reported:** 2026-12-28, a review of the header's one-line input, which had the same defect.
- **measured:** by reading: `takeover.wake_decision`, `rewake_decision` and `parked_wake.decide` ask `attended_seconds`, which knows only input that was submitted. A line the owner left unsent for more than 2 minutes is joined with the wake line and submitted. `drafts.stands(label)` (new, `lib/set_orch/fleet/drafts.py`) answers it and is not asked there.
- **fail direction:** loud but wrong: the agent gets the owner's half sentence as an order.
- **fixed when:** the three deciders return a not-now outcome while `drafts.stands` is true, held by tests.

### B-441 — the `agy` status line test fails on the docker run host and passes on the native one
- **state:** open.
- **reported:** 2026-12-28 by this session, while testing `local-auto-mode`.
- **measured:** `test_b429_agy_statusline_creates_idle_record_for_resumed_session` failed in four of four runs on the docker host (`rec_file.is_file()` is false) and passed in the full file on the native host, with the same `bin/set-agy-statusline`. `jq` and `ps` are present on both. The cause is not known.
- **fail direction:** noise: a red run that says nothing about the change under test.
- **fixed when:** the test passes on both hosts, or names the missing tool and skips.

### B-440 — `agy_ecosystem.py` caps bridged always-on rules at 36 KB total / 12 KB per file, truncating large family rules
- **state:** closed (2026-12-28, this commit). Raised `MAX_RULES_CHARS` to `120_000` and `MAX_SINGLE_RULE_CHARS` to `60_000` in `lib/set_orch/fleet/agy_ecosystem.py`, and added UTF-8 byte-bounded line splitting (`_split_oversized_section`) in `collect_claude_messages()` so every emitted `SessionStart` `systemMessage` step stays within `MAX_SYSTEM_MESSAGE_CHARS` (30,000 bytes) even when a single rule exceeds 30 KB or uses multi-byte UTF-8. Held by `test_b440_large_always_on_rules_survive_and_chunk_under_system_message_cap` in `tests/unit/test_agy_harness.py` (43 passed on `itldev1`; Sonnet `set-verdict code-reviewer` GO).
- **reported:** 2026-12-25 by a peer project's desk, over the bus.
- **measured:** `lib/set_orch/fleet/agy_ecosystem.py:31-32` capped bridged always-on rules at `MAX_RULES_CHARS = 36_000` and `MAX_SINGLE_RULE_CHARS = 12_000` while a single family rule file reaches ~44 KB and combined always-on rules reach ~101 KB, causing truncation and demotion to `scoped_index` on `agy` coordinators.
- **fail direction:** silent: an `agy` coordinator started without most of its always-on project rules.
- **fixed when:** a 44 KB single rule and ~88 KB combined always-on rules are all bridged intact into `collect_claude_messages()`, with every step `<= MAX_SYSTEM_MESSAGE_CHARS`, held by unit tests.

### B-439 — `set-hook-disk-scan` blocks normal repo searches under `/mnt`, `/media`, `/run/media` and refuses `command -v find` from a home folder
- **state:** open
- **reported:** 2026-12-27 by a peer session (from a Claude Sonnet review), over the bus.
- **measured:** by reading `bin/set-hook-disk-scan`: (1) line 32 `ROOT` includes `\/(?:media|mnt)(?:\/.*)?|\/run\/media(?:\/.*)?` which matches any depth under `/mnt`, `/media`, `/run/media`; combined with `isRoot(p, cwd)` resolving relative paths against `cwd` (lines 64–71, 328), a repository located under `/mnt/...` has pathless Grep/Glob, `find .`, and `grep -r x src` refused; (2) lines 74 and 221 place `"command"` in `PREFIX` and skip forward until a walker word is found, so `command -v find` (or `du`/`tree`/`fd`) treats `find` as the executed command with no path argument and refuses it from a home folder.
- **fail direction:** fail-closed (false positive): legitimate commands in mounted repos and `command -v <walker>` checks are blocked.
- **fixed when:** `ROOT` matches mount roots without blocking subdirectories of repositories inside them, `command -v`/`-V` is not treated as running a walker, and both cases are pinned by unit tests in `tests/unit/test_disk_scan_guard.py`.

### B-438 — `agy` auto-clear leaves the cleared conversation's background tasks (`schedule` cron, `sac wait`) active, causing split-brain wakeups
- **state:** open (partial mitigation in `set-core`: `bin/set-agy-statusline` and `bin/set-hook-agy-session` now track `supersededSessions` per `agy` PID so a waking cleared conversation cannot overwrite `<pid>.json`, re-arm auto-clear, or trigger Stop continuations/relays, and receives a stop-and-cancel `systemMessage` on `PreInvocation`; root fix — cancelling timers/background tasks before `/clear` in `set-claude-handoff` or recycling the `agy` PID on `--resume <new_sid>` after `/clear` — remains open).
- **reported:** 2026-12-28 by a consumer project's session, over the bus; **second live incident** reported 2026-12-28 15:21 CET by a second consumer project's `agy` coordinator.
- **measured:** (1) 2026-12-28 03:35–03:50 CET in a live `agy` coordinator: after auto-clear ran `/clear` and spawned a successor conversation inside the same `agy` PID, the old conversation's background tasks (`schedule` cron, `sac wait`, and a running shell task) were not cancelled and woke the old conversation at 454k tokens while the successor was active in the foreground. Verified `.claude/skills/handoff/SKILL.md` and `set-claude-handoff` contain no instruction or pre-clear hook cancelling active `schedule` / `sac wait` tasks before `/clear`. (2) 2026-12-28 15:18–15:22 CET in a second live `agy` coordinator (after auto-clear at 14:28 CET): `agy` runs an embedded per-PID language server (`agy server status` inactive), so the cleared conversation kept both its in-process `schedule` timer and its `sac wait --once` child process alive inside the same `agy` PID, woke concurrently with the successor at 15:18 CET, sent a duplicate report, overwrote the shared handoff file, armed a new 19:15 timer, and — via `bin/set-hook-agy-session` overwriting `<pid>.json` back to the cleared 416k conversation and running `eco.run_handoff_arm` — re-armed auto-clear (risking a third fork).
- **fail direction:** fail-open (split-brain): two conversations inside the same `agy` process act concurrently on the same thread, and the cleared conversation can flip the PID's session record back to itself and trigger another `/clear`.
- **fixed when:** the handoff/auto-clear procedure cancels active `schedule` and `sac wait` background tasks before `/clear` and/or fleet auto-clear recycles the `agy` PID onto `--resume <new_sid>` after `/clear` (and `agy` pre-clear cancels background tasks), verified so a cleared conversation receives no post-clear wakeups.

### B-437 — fleet-started interactive `agy` in an untrusted worktree stalls silently on the trust prompt with `session_id=null`
- **state:** open (addressed alongside `B-451` via `2113ff1c` + opt-in `fleet.auto_trust_worktrees` worktree trust inheritance; keeping open until live verification closes both)
- **reported:** 2026-12-28 by a consumer project's session, over the bus (two `set-fleet-start --kind fix` interactive `agy` starts in worktrees sat with `session_id=null` and zero brain transcript).
- **measured:** inspected `agy` CLI logs (`cli-20261228_023338.log`, two starts at 02:33:38, and `cli-20261227_205615.log`): `agy` checks `~/.gemini/antigravity-cli/settings.json`'s `trustedWorkspaces` by exact directory path (not inherited from `$HOME` or the parent repo). For an unlisted worktree path, `agy` launches its TUI (`Starting CLI program` / `CLI ready for user input`), parks indefinitely on its workspace-trust prompt, and never runs `-i` (`HandleUserInput`), creates a conversation, or fires `SessionStart` (`delivered: false`, `session_ids: []`). In the 2026-12-27 log, accepting the prompt 4 h 07 m later added the path to `trustedWorkspaces`, reloaded hooks, and immediately executed `-i`. In code: `lib/set_orch/fleet/desk.py:317` (`trusted_by_runtime`) only checks Claude's trust file (not `agy`'s `trustedWorkspaces`), and `POST /api/fleet/agents` (`lib/set_orch/api/fleet.py:1908-1950`) performs no trust pre-check for interactive `agy` starts.
- **fail direction:** silent stall: `set-fleet-start` returns 200 and records an open mandate while the agent never starts its first turn.
- **fixed when:** `trusted_by_runtime` and interactive `agy` fleet starts check `agy`'s `trustedWorkspaces` and refuse loudly with an actionable `not-trusted` message (or surface the trust prompt in fleet state), held by unit tests.

### B-436 — `watch-auto-clear.sh` computes Claude project slugs without replacing dots, stalling auto-clear in dotted paths (e.g. `~/.cache/...`)
- **state:** closed 2027-01-01. Fixed upstream (`set-claude-handoff` `78daaa4`), in this tree (`b181050b`) and deployed to 42 projects, 41 running watchers restarted; in the 75 s after it no watcher typed into a session. Seen live the same day: 26 s after the restart of one project's watcher, which runs the package itself, it cleared and continued a worker parked under `~/.cache/`.
- **reported:** 2026-12-28 by a consumer project's session, over the bus.
- **measured:** `.claude/hooks/watch-auto-clear.sh:463` (and upstream `set-claude-handoff` `templates/watch-auto-clear.sh:463`): `slug=$(printf '%s' "$cwd" | sed 's/\//-/g')` turns a dotted worktree path (`~/.cache/<lanes>/<wt>`) into `-home-<user>-.cache-...`, whereas Claude Code replaces `.` with `-` too (`-home-<user>--cache-...`). Measured on 3 workers in `~/.cache/...` worktrees: all 3 hit 400k, armed handoffs, and stalled with `idle:transcript missing`.
- **measured again 2027-01-01:** a second report (engagement `e-14e56a90b03c`) names four more parked workers. For one of them the `/`-only name does not exist under `~/.claude/projects/` and the name with every character outside `[a-zA-Z0-9]` replaced does. The request had been held for a desk that never went live, so nothing had moved since 2026-12-28; it was sent again as a direct one.
- **fail direction:** silent: auto-clear never fires for Claude sessions running in worktrees under dotted directories.
- **fixed when:** `transcript_for_record` normalises slugs identically to Claude Code (replacing `/` and `.` with `-`), upstream fix lands in `set-claude-handoff`, and `.claude/hooks/watch-auto-clear.sh` is updated with a test covering dotted paths.

### B-435 — `work_close` never closes a work agent whose requester has ended
- **state:** open (lifecycle policy change; plan alongside B-102 and B-434).
- **reported:** 2026-12-28 by a peer project's session, over the bus, on the owner's instruction.
- **measured:** `lib/set_orch/fleet/work_close.py:82-116`: `decision()` checks `is_work_agent`, operator takeover, active state/attention, `waiting_on`, and `last_movement_seconds`, and never inspects whether `mandate.requested_by` is still live or has ended. Measured 2026-12-28: 8 or more finished work agents started by a coordinator that had already exited stayed open.
- **fail direction:** silent leak: orphaned work agents whose requester has exited remain running until manually stopped (compounded when B-102 masks their idleness).
- **fixed when:** `work_close` (or the fleet sweep) handles a quiet work agent whose requester has ended (without operator takeover) and closes it, held by unit tests.

### B-434 — `set-fleet-mandate done` checks unticked tasks across the whole change instead of the mandate's own scope
- **state:** open (contract change to `set-fleet-mandate` / `fleet-work-agent-done`; requires an OpenSpec change).
- **reported:** 2026-12-28 by a peer project's session, over the bus, on the owner's instruction.
- **measured:** `lib/set_orch/fleet/mandate_cli.py:617-637` calls `close_record.open_work(record)`, which counts every unticked task in the mandate's declared `change` and refuses with exit 3 whenever any task remains unticked. Measured on 2026-12-28 across 11 finished planning and single-group work agents: 6 ran `done` and were refused with 31–63 unticked tasks belonging to later groups of the same change, then fell back to `--partial` (which leaves the mandate open); 4 more used `--partial` from the start; 1 never tried.
- **fail direction:** fail-closed into immortality: planning and single-group workers cannot end their own mandate when their slice is finished, so they stay open indefinitely.
- **fixed when:** a mandate can declare its own scope (or a scoped `done` form can record remaining change tasks while closing the worker's mandate) so a finished slice worker ends cleanly while the B-348 guard still refuses an incomplete full-change worker, held by unit tests.

### B-433 — `set-hook-agy-session` discards `sac hook stop` block decisions for unread bus mail
- **state:** closed (2026-12-26). `agy_ecosystem.run_sac_stop()` invokes `sac hook stop` with `SET_AGENT_TRIAGE=off` (avoiding sequential multi-room letterbox waits that could outlast `agy`'s 10 s Stop hook timeout after `shouldNudge` spends the nudge), passes the closing `PLANNER_RESPONSE` text as `last_assistant_message`, and translates `{"decision": "block", "reason": ...}` into `agy`'s Stop contract `{"decision": "continue", "reason": ...}`. `bin/set-hook-agy-session` keeps the session record `busy` during the check, skips it on `continuationActive`, non-normal `terminationReason`, and one-shot `-p` PIDs, and suppresses `_maybe_launch_agy_relay` when continuing. Measured: `tests/unit/test_agy_harness.py` (42 passed on `itldev1`).
- **reported:** 2026-12-26 by `set-verdict code-reviewer` during the B-430 Part 2 review.
- **measured:** by reading `lib/set_orch/fleet/agy_ecosystem.py:625-629` and `bin/set-hook-agy-session:376`: `sac hook stop` (`stop.mjs`) returns `{"decision":"block","reason":...}` and marks its one-time mail nudge as spent, while `run_sac_hook()` reads only `hookSpecificOutput.additionalContext` and the `Stop` branch ignores the return value.
- **fail direction:** silent: unread bus mail on an `agy` session consumes its one-time stop nudge without announcing it to the model.
- **fixed when:** `set-hook-agy-session` forwards a `sac hook stop` block decision in the form `agy`'s `Stop` hook honours, held by a unit test.

### B-432 — milestone completion email silently skips because `notifications.send_email` does not exist
- **state:** closed (2026-12-26). Added `notifications.send_email(subject, html_body, to_addr="")` sharing the B-431 no-redirect Resend transport with `_send_email`, removed the silent `ImportError`/`AttributeError` swallow in `milestone._send_milestone_email()`, HTML-escaped dynamic table values, and logged exception class on delivery errors. Measured: `tests/unit/test_milestone.py` and `tests/unit/test_discord_webhook.py` passed on `itldev1`.
- **reported:** 2026-12-26 by `set-verdict code-reviewer` during the B-431 review.
- **measured:** by reading `lib/set_orch/milestone.py:171` (`from .notifications import send_email` inside `except (ImportError, AttributeError): return`); `lib/set_orch/notifications.py` defines `_send_email` and `send_summary_email`, not `send_email`.
- **fail direction:** silent: milestone completion emails are never sent and nothing is logged.
- **fixed when:** `_send_milestone_email` calls an existing notification function and a unit test verifies delivery is invoked.

### B-431 — notification helpers pass API keys / webhook URLs in curl argv and log TimeoutExpired commands
- **state:** closed 2026-12-26: `lib/set_orch/notifications.py` now sends Resend emails and Discord webhooks via a no-redirect `urllib.request` opener (no `curl` subprocess / argv exposure, `https://`-only and control/whitespace-free webhook URLs, CR/LF stripped from API key, logs only exception class + HTTP status), and `lib/notify-email.sh` passes the sanitized `Authorization` header on stdin via `curl -H @-`. Held by 15 unit tests in `tests/unit/test_discord_webhook.py` (passed on `itldev1`) and reviewed `GO` via `set-verdict code-reviewer`.
- **reported:** 2026-12-25 by `set-verdict code-reviewer` during the B-390 review.
- **measured:** by reading `lib/set_orch/notifications.py` (lines 168, 181, 240, 248) and `lib/notify-email.sh` (line 60): `curl` receives the Resend API key (`-H`) and Discord webhook URL on its command line, and `notifications.py` logs the raw exception object on error (where `subprocess.TimeoutExpired` prints the command list including the secret).
- **fail direction:** silent: process listings and timeout logs can capture live keys or webhook URLs.
- **fixed when:** notification transports pass headers/URLs on stdin (`-H @-` / `-K -` or `urllib`) and log only `type(exc).__name__`, held by unit tests.

### B-430 — a request that starts a Neon desk is never delivered: the desk has no bus seat in time
- **state:** open (two root causes fixed in code; awaiting live cold Neon desk `set-fleet-ask` acceptance check): (1) `sac_bus_env()` only read `SET_AGENT_NAME=`/`SET_AGENT_ROOM=` from `.claude/settings*.json`, returning `None` for portable `sac hook` lines and plugin-wired hooks (`d334171a`); (2) measured live on 2026-12-26 on a running Neon desk whose `PostToolUse` heartbeat left `seat: null`: `run_sac_hook()` did not export `CLAUDE_CODE_SESSION_ID` (which `sac hook heartbeat` reads from env, not stdin) or `SET_AGENT_OWNER_PID` (required by `set-agent-comm`'s `ownerPid()`, which otherwise walks only for `claude` ancestors and records the exiting hook PID, marking the seat `gone`). Now `run_sac_hook()` exports `CLAUDE_CODE_SESSION_ID` and `SET_AGENT_OWNER_PID` (`"0"` when `owner_pid` is `None`), strips inherited `CLAUDE_CODE_MESSAGING_SOCKET`, and `set-hook-agy-session` passes `owner_pid=pid` on `SessionStart`, `PostToolUse` heartbeat, and `Stop`. Held by `test_b430_run_sac_hook_exports_session_id_and_owner_pid` in `tests/unit/test_agy_harness.py`, isolated-store `sac hook heartbeat` probe (`liveness: "live"`), and live `set-core#b8cece8c` `PostToolUse` heartbeat (`liveness: "live"`, `instructable: true`).
- **reported:** 2026-12-25 by this session, handing a project over to a new desk.
- **measured:** `set-fleet-ask <project> …` started the desk on `agy` and then said `not sent — desk-not-ready: the desk did not obtain a bus seat within 60 seconds`. The desk ran and was working; `/api/fleet/agents` still gave its row `seat: null` about four minutes later. Of five other Neon coordinators, three had a seat at that moment and two (one 50 minutes old) had none. Why some never get one was not looked for. B-393 is the same refusal for a cleared desk.
- **fail direction:** loud for the caller, but the started desk works without the request it was started for; and an unattended caller (a timer) loses the request. Coordinators default to Neon now, so this is the ordinary case.
- **fixed when:** a request to a project with no desk reaches the new Neon desk, by its seat or by its terminal.

### B-429 — a resumed `agy` session has no known status until its first turn
- **state:** fixed 2026-12-25 (verified by unit tests; next real owner restart confirms live wake). `bin/set-agy-statusline` now recovers `--resume`/`--conversation`/`-r` from `/proc/<pid>/cmdline` when no `agy-sessions/<pid>.json` exists yet and writes an atomic no-clobber `status: "idle"` record (skipping `-i`/`--prompt-interactive`/`-p` launches and never overwriting an existing record). `owner_restart.caller_pid()` also walks `/proc` for the outermost agent ancestor so an `agy` caller does not block its own restart. Held by `test_b429_agy_statusline_creates_idle_record_for_resumed_session` (`tests/unit/test_agy_harness.py`) and `test_b429_caller_pid_finds_agy_ancestor_when_claude_pid_unset` (`tests/unit/test_fleet_owner_restart.py`).
- **reported:** 2026-12-25 by this session, after an agent-owner restart.
- **measured:** that restart woke all 10 Claude sessions and none of the 5 `agy` ones that came back (`set-fleet-owner-restart --status`: `not-idle-in-time`). `wake()` waits for a status record of the new pid; `~/.local/share/set-core/agy-sessions/<pid>.json` did not exist for any of them four minutes later, because `agy` runs no session hook before the first turn.
- **fail direction:** an interrupted `agy` session stays stopped with only a line in the report; and the next owner restart is refused, because an unknown status counts as busy.
- **fixed when:** after a restart a resumed `agy` session at its prompt reads as idle and gets the wake line.

### B-428 — a renamed agent came back from a restart on the wrong provider
- **state:** closed (`d6d0d904`); in force from the next start of the agent owner
- **reported:** 2026-12-25 by this session: one of 16 sessions was missing after an agent-owner restart.
- **measured:** the provider record is kept under the unit the agent was started in, a restore looks it up by the current label, and a rename changed only the label. The renamed `agy` agent was found unrecorded, resumed with `claude --resume`, and exited with code 1 after 1.1 s. That it had been renamed is inferred (roster and the earlier restart report); the log of that day is gone. Its conversation was intact; it was restored by hand on `agy`.
- **fail direction:** the agent is lost from the fleet, or resumes on another account without a word.
- **fixed when:** `test_a_renamed_agent_is_recovered_on_its_own_provider_twice` and its three neighbours in `tests/unit/test_fleet_owner_provider.py` pass.

### B-427 — two overlapping git commands of one session can make its own staged file look foreign
- **state:** closed 2026-12-25: `bin/set-hook-checkout-guard` now serializes per-session state access with an `fcntl.flock` lock, uses a per-PID temp file on `save_state`, and keeps a bounded `pending_pres` queue (matched by `tool_use_id` when present, else FIFO). Held by `test_b427_interleaved_add_pairs_leave_both_files_owned_and_foreign_refused` (`tests/unit/test_checkout_guard.py`).
- **reported:** 2026-12-25 by the review of the `agy` command guards.
- **measured:** by reading only. `bin/set-hook-checkout-guard` keeps one `pending_pre` snapshot per session: of two overlapping `git add` calls the first after-command run consumes it and the second records nothing, so a later `git commit -m x` is refused over the session's own file. Both writers also share one `.tmp` name. Whether `agy` or Claude overlaps two shell calls in one session was not measured.
- **fail direction:** refuses too much; the remedy the message names (commit by path) works.
- **fixed when:** a test with two interleaved before/after pairs leaves both files owned.

### B-426 — auto-clear watchers cannot write their no-dedupe memory and repeat every pass
- **state:** open (root cause measured 2026-12-26; routed to `set-claude-handoff` as engagement `e-570294108519`).
- **reported:** 2026-12-25 while looking for B-425.
- **measured:** `journalctl` shows about 110 "No such file or directory" lines per 10 minutes from `watch-auto-clear.sh` of several projects since 08:54 (their `/tmp/set-handoff-no-dedupe-<pid>` folder is gone while they run). Measured 2026-12-26 in the deployed `watch-auto-clear.sh` (from `set-claude-handoff`): `NO_DEDUPE_DIR` is created once at startup (line 265) and never recreated inside `no_log_due()` (line 308) when `/tmp/set-handoff-no-dedupe-<pid>` is pruned while the watcher runs.
- **fail direction:** noisy journal spam (~110 lines / 10 min) and lost per-pass verdict deduplication until restart.
- **fixed when:** `set-claude-handoff` recreates or relocates `NO_DEDUPE_DIR`, redeploys to projects, and the journal stays free of these lines for an hour with watchers up.

### B-425 — /tmp/claude-<uid>/s, every session's scratchpad, is removed while sessions run
Reported 2026-12-25 by itline-ai-plus, twice that day (00:43, about 15:37); only `s` goes. Measured from transcripts:
used successfully at 15:37:24 CET, missing at 15:37:30. Not named by any `rm` in a Claude transcript of the window;
no local heavy run overlapped. The remover is not known. A temporary user unit `set-scratch-watch`
(`~/.local/state/set-core/scratch-watch/`) logs all processes when an entry of `s` goes. Fixed when the remover is
named and stopped; remove the unit then.

### B-424 — two headless paths can still search the whole disk
- **state:** open (partially fixed 2026-12-26; awaiting live payload capture from an `agy` surface that exposes `find_by_name`/`grep_search`).
- **reported:** 2026-12-25 (from the disk-scan guard work). `set-hook-disk-scan` covers `run_command` for `agy`, not its native `find_by_name`/`grep_search` tools (their argument names are not measured); the auto-answer decider fork runs with `disableAllHooks` and has `Grep`/`Glob`. Measured by reading `lib/set_orch/fleet/auto_answer.py` (FORK_FLAGS) and the hook's matcher; no walk by either has been seen.
- **progress (2026-12-26):** (1) restricted `lib/set_orch/fleet/auto_answer.py` `FORK_FLAGS` to `--tools Read` (removing `Grep`/`Glob` completely while keeping `disableAllHooks: True` and omitting `--setting-sources` so `permissions.deny` and project/user rules stay intact); (2) extended `bin/set-hook-disk-scan` and `install.sh` + `~/.gemini/config/hooks.json` to guard `find_by_name|find|grep_search|grep|glob|search_directory` (with lexical `..`/`/./`/home normalization, `file:` URI decoding, and root/relative-`cwd` checks across shell and tool protocols), using protobuf field names extracted from `~/.local/bin/agy` (`1.6.4`). Note: `agy` CLI `1.6.4` itself exposes only `run_command`/`read_file`/`write_file`/`edit_file` (not `find_by_name`/`grep_search`), so a live `agy` native-search-tool payload has not yet been captured; unit tests cover all binary-derived shapes.
- **fixed when:** a probe of each against `/` is refused.

### B-423 — a change coded outside the apply-cycle leaves no ledger row, so its cost is invisible per change
- **state:** open. A wish, advisory.
- **reported:** 2026-12-25 by a consumer project's session, over the bus.
- **measured:** by the reporter, not re-measured here: one change coded by a session took 80 requests in 37 minutes re-reading 17.3 M cached tokens, and the ledger has no row for it.
- **fail direction:** quiet: the cost of such a change is counted nowhere.
- **fixed when:** a session or subagent that codes a change leaves a row (change, model, requests, cache reads, minutes), and the archive step names a missing one.

### B-422 — a failed prepare on a host can end in a local run that looks like red tests
- **state:** closed 2026-12-25: `prepare()` now raises `PrepareError(TransportError)` carrying the prepare exit code (or `EXIT_TIMEOUT` on `RunLimit`), and `run_heavy()` tries any remaining eligible host but stops with the prepare's own exit code and message instead of falling back to a local run when no host can take it. Held by `test_b422_failed_prepare_with_no_other_host_does_not_fall_back_to_local` and `test_b422_failed_prepare_tries_next_host_before_stopping` (`tests/unit/test_heavy_runs.py`).
- **reported:** 2026-12-25 by a consumer project's session, over the bus: after a failed install on the host, the run went on locally in a worktree with no `node_modules`, and 84 test files were red.
- **measured:** by reading `lib/set_orch/heavy_runs.py`: a failed prepare raises `TransportError`, the same error as a host that cannot be reached, so the loop skips that host and tries the next one, "else this machine". Nothing asks whether this tree has what the prepare would have installed. The reporter's run itself was not re-measured.
- **fail direction:** misleading: a missing install reads as the project's failing tests.
- **fixed when:** a run whose prepare failed, with no other host to take it, ends with its own exit code and message instead of running here, held by a test.

### B-421 — nothing keeps a prepare from rebuilding node_modules under another run's tests
- **state:** closed 2026-12-26: `_run_on_synced` in `lib/set_orch/heavy_runs.py` now uses a per-copy reader-writer `flock` (`copy-locks/<host>--<copy>.lock`) plus a preparer serialization gate (`copy-locks/<host>--<copy>.prep.lock`, strict hierarchy gate → copy): runs hold `LOCK_SH` while syncing and executing, `prepare` upgrades via the gate to `LOCK_EX` (printing/logging on contention, letting a second fresh run re-check under `LOCK_SH` and run tests concurrently without waiting on the first run's suite), `_sync_with_lock_hash` verifies lockfiles are unchanged across `sync()` and passes that exact digest to `prepare()`, mark-write exit codes are checked, and 3 mismatched attempts fail closed with `PrepareError`; `record()` / `run_heavy()` now record `tree` (`tree_name(project, root)`) in `ledger.jsonl`. Held by 7 new tests in `tests/unit/test_heavy_runs.py` (207 passed) and reviewed `GO` via `set-verdict code-reviewer`.
- **reported:** 2026-12-25 by a consumer project's session, over the bus: 88 test files of one shard failed with `ERR_MODULE_NOT_FOUND` although the packages stood in the copy.
- **measured:** the failing shard ran on the native Linux host from 01:59:39 to 02:00:27 (ledger, and `/home/…` paths in its log, not the container's `/w`), not in the container that was looked at. That copy's `node_modules` was rewritten and its mark written at 02:01:58, so an install ran in the same copy within two minutes. What broke the tree at 01:59 is NOT measured: npm's logs there had rotated, and the ledger does not name the tree a run came from. In the code, `_run_on_synced` takes no per-copy lock, so one run's `npm ci` can empty `node_modules` while another run of the same tree is testing.
- **second case, 2026-12-25 02:15 (reported by the same session, not re-measured here):** two runs of one fresh copy started at the same moment, both said `preparing (lockfiles changed)`, and the second npm install failed on a missing file under `node_modules/esbuild`. So a lock around the prepare has to cover two prepares, not only a prepare and a run.
- **fail direction:** misleading: a red suite for no reason of the project's.
- **fixed when:** a prepare waits until no run uses the copy and a run waits out a prepare, held by a test; and the ledger names the tree.

### B-420 — what a heavy run leaves running on a host stays there after the run
- **state:** closed 2026-12-26: `grouped_command` in `lib/set_orch/heavy_runs.py` now exports `SET_HEAVY_RUN_TAG=<tag>`, runs the command in a subshell `( cmd )`, and runs post-exit cleanup (`_scan_alive` in the current shell filtering exited `ps`/`grep` via `kill -0`, `SECONDS`-bounded grace loop) terminating leftover members of `$g` and (on hosts with `/proc`, i.e., Linux; macOS keeps pgid cleanup) `setsid`-detached descendants carrying `SET_HEAVY_RUN_TAG=<tag>` before removing the mark and exiting with `$rc`. `stop_remote` verifies `$g` still belongs to `<tag>` before signalling it, kills both `$g` and `/proc` tag matches, and records unreachable stops for `sweep_pending_stops` (B-412). Held by 8 new tests in `tests/unit/test_heavy_runs.py` (215 passed on `itldev1`) and reviewed `GO` via `set-verdict code-reviewer`.
- **reported:** 2026-12-24 by a consumer project's session, over the bus, as 1787 leftover login sessions on the Linux host.
- **measured:** 1814 sessions in state `closing`, of which 14 still have a scope with processes; the others are only logind's records. The 14 hold node processes started by test runs (a preview server, a capture command) up to 48 hours old, under runner copies. The host had 25 GB of memory available, so nothing was failing for it.
- **fail direction:** quiet: memory and ports of the host are used up slowly by runs that reported their result long ago.
- **fixed when:** a run whose command leaves a detached child behind ends with no process of that run on the host, held by a test; and a run stopped on the way does the same (see B-412).

### B-419 — the runner never removes its copies from a host, so the host's disk fills up
- **state:** fixed 2026-12-25 (change `heavy-run-gone-worktree-copies`): the runner records each copy's source tree and removes the copies of gone ones, held by `test_a_gone_worktrees_copy_is_removed_from_the_host` and its two neighbours. Copies without a record (synced before the fix) on a host other than box2host are not touched; box2host's were cleaned by hand the same day, three kept for files git does not know.
- **reported:** 2026-12-24 by a consumer project's session, over the bus: two test suites had failed there with 1 GB free of 109 GB, and the host was taken out of the list.
- **measured:** `~/set-offload` held 30 copies, 12 GB, 220 MB to 1.7 GB each; 5 belonged to worktrees that no longer exist here. Copies deleted by hand had left their mark in `.set-heavy-prepared`, and a mark without its copy makes a later run of the same path skip the install.
- **careful:** a copy can hold the only trace of a deleted worktree's uncommitted work. One of the five had 26 changed files; they were compared with a release tag before it was deleted.
- **fail direction:** loud but misleading: a full disk shows up as failing tests of whichever project runs next.
- **progress 2026-12-24:** the free-space refusal is in (`check_free_space`, change `heavy-run-host-free-space`). The same day the other host filled up (319 MB free) and 36 copies were removed by hand. Still open: the runner does not remove the copies of worktrees that are gone.
- **fixed when:** the runner removes the copy and the mark of a worktree that is gone from this machine, refuses a host whose free space is under a set bound and says so, both held by tests.

### B-418 — answering an agent's question is not counted as the person writing into it
- **state:** closed (2026-12-26).
- **reported:** 2026-12-24 by the user: an agent started half an hour earlier, whose question he had answered, was not in the "latest" view.
- **measured:** its transcript holds an `AskUserQuestion` at 14:26 and "The user answered: …" at 14:33; the listing gave `last_human_input_seconds: null`. The answer is a `tool_result`, and the reader counts typed turns only.
- **not to be fixed blindly:** the auto-answer decider answers through the same call and leaves no mark (B-362), and the idle close, the work close and the takeover read the same field. Counting every answer would make a decider's answer look like a person's.
- **fail direction:** the agent the person has just dealt with is ranked as never written into, and the work close does not know that he took it over.
- **fixed by:** (1) `question_relay.collect_sources` now falls back to the answer file's `by` field (`"auto-answer"`), exporting `AUTO_ANSWER_SUFFIX` so both `answer_output` and `relay_backfill.carry` mark decider-written `AskUserQuestion` answers with `[via auto-answer]` while operator answers stay unmarked (or `[via discord]`); (2) `state._human_entry_epoch` counts person-answered `AskUserQuestion` results (`toolUseResult` `questions`/`answers`, legacy `tool_result`-only transcripts, and pulled-in `[fleet] Your question(s) … answered` lines) while excluding `[via auto-answer]` replies, error results, ordinary tool results, and decider continuations (`INJECTED_PREFIXES`); (3) `auto_answer.operator_turns_dated` reads `toolUseResult["answers"]` directly when present and ignores `[via auto-answer]` answers so the decider never quotes its own previous answer (even one containing quotes) as an operator turn. Measured: `test_fleet_input_attention.py`, `test_fleet_human_deep.py`, `test_fleet_work_agent_done.py`, `test_question_relay.py`, `test_relay_backfill.py`, `test_auto_answer.py`, `test_auto_answer_worker.py`, and `test_relay_discord.py` passed on `itldev1`.
- **fixed when:** an answer given by the person sets the field and one given by the decider does not, held by a test of each.

### B-417 — a project's record that failed to load once stays unreadable in the "Reopen recorded sessions" window
- **state:** open (fixed in code 2026-12-25; pending live browser check per `ui-quality.md`): `AcrossProjectRow` (`web/src/components/FleetRestore.tsx`) resets `answer` from `'failed'` to `null` when toggled, treats `unreadable: true` as `'failed'`, and offers an inline `retry` control beside the unreadable notice. Held by `web/tests/unit/fleetRestoreAcross.test.tsx`.
- **reported:** 2026-12-24 by the user, with a screenshot: "this project's record could not be read", asked as "where did the projects go".
- **measured:** the screenshot was taken 29 s after a dashboard restart (14:50:55); at 14:55 `GET /api/fleet/roster/<project>` answered 200 in 0.06 s with all 84 entries. By reading: `AcrossProjectRow` (`web/src/components/FleetRestore.tsx`) reads only while `answer === null`, so `'failed'` is kept until the whole window is closed; folding the project and opening it again reads nothing.
- **fail direction:** alarming and false: one short outage looks like lost records.
- **fixed when:** a test lets the first read fail, folds and opens the project, and sees its entries.

### B-416 — a renamed agent that clears itself is recorded as ended while it runs
- **state:** fixed 2026-12-24 (`07ca9103`, found after it): the watch measures the unit the agent runs in, held by `test_a_renamed_agent_is_measured_by_the_unit_it_runs_in`. The false records already written stay until they are dismissed.
- **reported:** 2026-12-24 by this session, while answering B-417.
- **measured:** two close records with reason `gone`, at 14:33:35 and 14:39:05, for two agents that were live in the listing at 14:55, both in a unit named after their earlier label. The first was written 6 s after that agent's `/clear`. `GoneWatch.observe` (`lib/set_orch/fleet/close_record.py`) asked systemd for a unit named after the NEW label, which does not exist.
- **fail direction:** a false alarm in the closes list, flagged as cut work, with a `resume` offered for a session whose agent runs.
- **fixed when:** the test above passes and fails without the fix.

### B-411 — one runaway process of one agent stalls the whole fleet, and the screen does not say so
- **state:** fixed 2026-12-24 (this entry's commit), on the owner's go: each agent scope carries `MemoryMax=16G` and `MemorySwapMax=2G` of its own (12G and 4G for the first half hour: node sizes its heap from the bound, and below 15G its default fell from 4288 to 2240 MB, which ended a web build), by a drop-in for the name prefix that also reaches the scopes already running, and a memory kill is read from the user journal and shown as the reason of a close, or on the row of an agent that survived it. Measured at a tenth of the figures, in a throwaway slice: the runaway process was killed after 0.9 s, its parent lived, a neighbour's slowest pass took 0.01 s. **Not covered:** the kernel picks the LARGEST process of the scope, so an agent with many small workers can lose its own process instead of one of them (the largest agent process measured that day was 479 MB); that agent is then reported as killed. The watchdog still does not name a kill. Several agents together can still press on the shared 22 GiB, each below its own bound.
- **reported:** 2026-12-24 by the user, who noticed that the developments seemed to have stopped.
- **measured:** the journal: `systemd-oomd` killed two agent scopes at 14:08-14:09, with the user service at 85-90 % memory pressure. All agents share one slice with `MemoryHigh=22G` (B-258) and no scope has a bound of its own; the slice's `memory.events` counts 44558 `high` events and no `oom_kill`. The agent that started it reported one process of 17.8 GB from an endless loop. In the minute 14:08 one session on the machine wrote to its transcript, against 3 to 11 in the minutes around it. The second agent killed was not the one with the runaway process.
- **fail direction:** quiet: every agent slows down together, an uninvolved one can be killed, and neither the fleet screen nor the watchdog names the kill.
- **fixed when:** a process that grows without end inside one agent's scope is stopped inside that scope while the other agents go on, and a killed agent is reported on the fleet screen with the reason.

### B-410 — the CLI's Claude account is shown under the name of an account that is not logged in
- **state:** fixed 2026-12-24 (this entry's commit): the live token is named by the CLI's own record of who is logged in; the account store's `active` mark decides only where that record says nothing. Purging an account that is not logged in no longer moves the CLI to another stored login.
- **reported:** 2026-12-24 by this session: the pooled Claude number moved between 12 % and 19 % on two screenshots taken seconds apart.
- **measured:** the CLI account carried the same weekly share and the same reset minute as another subscription's browser session, and not those of the browser session with its own name. The store's `active` name was written in August; the CLI's identity file names the other account. `_cc_accounts` (`lib/set_orch/usage/accounts.py`) gave the live token to the `active` name and its comment said a wrong figure was not possible. When that read failed for a minute, the browser session's figure took its place, hence the jump.
- **fail direction:** a confident wrong number: one subscription counted twice, another one hidden.
- **fixed when:** `test_the_live_token_is_named_by_who_is_logged_in` passes and fails without the fix.

### B-409 — a renamed agent that is resumed after a reboot no longer resolves as the requester of what it started
- **state:** fixed 2026-12-24 (this entry's commit): the roster keeps the names a session had before a rename, and a requester is also looked up by them. Split out of B-403, which fixed the case without a reboot.
- **reported:** 2026-12-24 by this session, while fixing B-403.
- **measured:** by reading, not by a run: `_by_name` (`lib/set_orch/fleet/requester.py`) matches a requester label against the scope unit first, because the unit keeps the name the agent was started under. A restore makes the unit from the label the roster holds, which is the new name (`lib/set_orch/fleet/restore.py`), so nothing live carries the old name any more.
- **fail direction:** the relation silently disappears, as in B-401 and B-403.
- **fixed when:** a test renames an agent, resumes it in a new unit, and a mandate naming the old label still resolves to it.

### B-408 — the idle close counts its 48 hours from the last `/clear`, not from the person's last line
- **state:** fixed 2026-12-24 (this entry's commit): the idle close reads the earlier sessions of the same process, and an earlier transcript that cannot be read keeps the agent. The two readers that type into a session still use the session's own age, which is the careful answer for them. Split out of B-400, which fixed the work-agent side.
- **reported:** 2026-12-24 by this session, while fixing B-400.
- **measured:** by reading, not by a run: `classify` (`lib/set_orch/fleet/idle_close.py`) compares the threshold with `attended_seconds(agent)`, taken from the current session log. A `/clear` starts a new log, so an earlier line of the person is not in it and the session's own age is used. The docstring there calls that the careful answer, so a fix is a decision about it and not only a repair.
- **fail direction:** keeps the agent. One that clears itself more often than every 48 hours is never closed as idle.
- **fixed when:** a test gives an agent a person's line 50 hours old in an earlier session and a `/clear` one hour ago, and `classify` closes it.

### B-407 — an `agy` agent that waits for the person, at a question or a permission prompt, is shown as working
- **state:** fixed 2026-12-24 (this entry's commit): an `agy` reply opens its calls until the step that answers each one, and the hook's record is corrected from the runtime's own conversation row.
- **reported:** 2026-12-24 by this session, checking whether B-406 also holds for `agy`.
- **measured:** two live `agy` 1.6.4 sessions, one stopped at `ask_question` and one at a permission prompt: `/api/fleet/work` gave `state: work` for both and both hook records said `busy`. The reader waited for a reply with status `WAITING`; 400 transcripts hold none, the reply is written as `DONE` with its calls, and 6857 of 6857 such replies have result i at step reply + 1 + i. In the same moment the runtime's row (`conversation_summaries.has_waiting_steps`) was 1 for both, and 0 after the answer. A prompt refused with Esc runs no `Stop` hook, so the record stayed `busy` with nobody working. A call made in parallel with the one that waits had its hook write `busy` 34 ms after the prompt opened. The existing test asserted the invented `WAITING` shape and passed.
- **fail direction:** calm: a question looked like work for as long as it was open. Every fleet `agy` starts with `--dangerously-skip-permissions`, so there it is mostly the questions that were hidden.
- **fixed when:** the tests under "B-407" in `tests/unit/test_agy_harness.py` pass. With the two functions disabled the first four written fail; the unreadable-row test guards the fallback and passes either way.

### B-406 — an agent stopped at a permission prompt is shown as working, so nobody sees that it waits for a decision
- **state:** fixed 2026-12-24 (`48405da6`, `cc189116`; both messages say B-404, a number another entry already had): a `waiting` record that is not older than the open call makes the agent `asking`, which every existing mark, counter and jump already reads.
- **reported:** 2026-12-24 by the user: agents had stopped on tool-use questions and the icon for a needed decision did not appear.
- **measured:** three live sessions with `status: waiting`. Two held an open `Bash` call and were reported `state: working`, `declaration_ignored: waiting`, one of them for 40176 s. The record's stamp was 0.1-0.2 s after the call's. `lib/set_orch/fleet/state.py` ignored `waiting` beside any open call, and a permission prompt always has one.
- **fail direction:** calm. The longer the agent waited, the more it looked like a long command; the work view said "one command has been running for 11 h".
- **fixed when:** `test_a_permission_prompt_is_asking_and_an_older_record_is_not` passes and fails without the fix.

### B-403 — an agent that was renamed starts others under its old name
- **state:** fixed 2026-12-24 (`b5c70698`): a requester label is matched against the scope unit first, which keeps the name the agent was started under. Not covered: a renamed agent that is resumed after a reboot gets a new unit (B-409).
- **reported:** 2026-12-24 by this session, before renaming live agents at the user's request.
- **measured:** by reading, not by a run: `default_requester` (`lib/set_orch/fleet/start_cli.py`) takes the requester from `SET_FLEET_LABEL`, which is fixed in the agent's environment at its start. `fleet_rename_agent` (`lib/set_orch/api/fleet.py`) updates the owner, the agent's own mandate, the roster and the layout; it does not touch mandates that name the old label as `requested_by`.
- **fail direction:** the relation silently disappears, for agents started before the rename and after it.
- **fixed when:** an agent started before or after its requester's rename still resolves to that requester, held by a test of both orders. Same family as B-401.

### B-402 — `set-fleet-mandate done` is refused when the requester is a label and not a seat, so a finished agent cannot end itself
- **state:** fixed 2026-12-24 (`b5c70698`): the done step looks up the seat of a requester recorded by label.
- **reported:** 2026-12-24 by this session; four finished agents had said so in their last message.
- **measured:** the transcripts of four work agents started by a desk hold the same answer: the bus refuses the done line because the agent is in several rooms and none was named, then "Nothing was ended or stopped." Their mandates have `requested_by` = the desk's label. `_pair_room` (`lib/set_orch/fleet/mandate_cli.py`) returns None for a requester without `#`, so the line goes out without a room. `default_requester` (`start_cli.py`) records the label whenever `SET_FLEET_LABEL` is set, so every start through `set-fleet-start` is affected. B-207 fixed the seat form only.
- **fail direction:** loud to the agent and invisible to the person: the finished agent stays open, and B-400 then disables the safety net that should close it.
- **fixed when:** a work agent whose requester is a label ends itself with `done`, with the requester live and with it asleep, held by a test of each.

### B-401 — an agent's recorded requester stops resolving once that requester goes through `/clear`
- **state:** fixed 2026-12-24 (`b5c70698`): `fleet/requester.py` resolves a requester through the mandates and the roster; the listing carries `started_by` with `live`, `ended` or `unresolved`.
- **reported:** 2026-12-24 by this session, while measuring why the relation map does not show who started what.
- **measured:** 21 of 37 live agents carry a requester. By exact seat or label, 17 resolve to a live agent; 2 name a seat whose session id was rotated by a clear (the roster lists both old ids under the label of an agent that is still live), 1 names a label that is no longer live, 1 names only a project. Over the 706 recorded work mandates of 30 days, the roster and the mandates' `session_ids` resolve 455 requesters by session id and 35 by label; 206 session ids are no longer in either.
- **fail direction:** the relation silently disappears, so a started agent looks like one nobody started.
- **fixed when:** a requester seat whose session id is an earlier one of a live label resolves to that agent, and one that has ended is shown as ended instead of missing; held by a test. Sibling of B-393 (the desk side of the same id change).

### B-400 — the auto-clear continuation counts as a person typing, so the safety net never closes a finished work agent
- **state:** fixed 2026-12-24 (`b5c70698`): text the framework types is recognised by how it begins, and a takeover by a person is kept on the mandate, so a later `/clear` cannot hide it. Not covered: `idle_close` still counts its 48 hours from the last `/clear` (B-408).
- **reported:** 2026-12-24 by the user, who could not tell which agents are finished; cause found by this session.
- **measured:** `work_close.decision` on the live listing returned `operator-took-over` for 14 of 18 work agents. The transcript entry behind `last_human_input_seconds` was the auto-clear watcher's own text for 9 of them ("IDLE WAIT RELOADED", "Autopilot continue"), which the runtime records as `origin.kind: human`, `promptSource: typed`; `_human_entry_epoch` (`lib/set_orch/fleet/state.py`) trusts that. One of the 14 was a person. For two more it was the start prompt itself, delivered over 3 minutes after the mandate was recorded, past `BRIEF_GRACE_SECONDS` (120 s). `idle_close` reads the same field.
- **fail direction:** keeps every such agent, which then costs a context re-read on each wake. Agents whose last line was `ALL DONE:` stood open 10 to 22 hours after their start; the 30-day median life of a work agent is 11 minutes.
- **fixed when:** a turn injected by the watcher, and the start prompt however late, are not human input, while a line a person typed still is; each held by a test over a recorded entry shape.

### B-396 — `set-disk scan --json` does not finish within minutes
- **state:** closed (2026-12-26). `lib/set_orch/disk_cleanup.py` now runs distinct `list:` commands concurrently in `contracts()` with a 15 s cap in `scan()` (`LIST_TIMEOUT_S = 15`, reporting `timed out after 15s (not measured)` in `problems` and `error`) while keeping `APPLY_LIST_TIMEOUT_S = 120` in `apply()`, caches `list:` results per `(repo, cmd)` across `contracts()` and `select()`, replaces per-directory `find` subprocesses in `fresh()` (checking nested directory mtime too) and `.git` detection with fail-closed `os.scandir` walks, caches raw-byte `git ls-files -z` (`os.fsdecode`) per repo in `select()`, and runs `cited()` across registered repos in parallel (`ThreadPoolExecutor`). Measured live on this machine (77 repos): `set-disk scan --json` completed in 33.2 s (was >6 min), returning 3 groups and reporting the 2 timed-out `list` groups as not measured; `tests/unit/test_disk_cleanup.py` passed on `itldev1`.
- **reported:** 2026-12-23 by another project's session, over the bus (over 6 minutes at 01:50).
- **measured:** `timeout -s INT 60 set-disk scan --json` → no output; interrupted inside a group's `list` command (`lib/set_orch/disk_cleanup.py`, `run`, 120 s limit per command). Which group is slow is not measured.
- **fail direction:** the cleanup gives nothing exactly when the disk is nearly full.
- **fixed when:** the scan prints its result on this machine within the skill's stated minute, a slow group reported as not measured.

### B-395 — `set-usage` gives nothing within minutes
- **state:** closed (2026-12-26). `gui/usage_calculator.py` now skips JSONL files whose `st_mtime` precedes the requested `since` window (with conservative skew margin for aware and naive datetimes), prefilters lines without `"usage"` before parsing JSON, parses each matching line once (`_parse_line_with_key`), and aggregates `per_model` in place instead of O(N*M) dict copies. Measured live on this machine's 28 GB `~/.claude/projects` store: `set-usage --format json` (5 h default) completed in 4.45 s (was >110 s timeout / exit 124) and `--week` in 27.96 s; `tests/unit/test_usage_calculator_dedupe.py` passed on `itldev1`.
- **reported:** 2026-12-23 by another project's session, over the bus.
- **measured:** `timeout 110 set-usage` → exit 124, no figure. Interrupted at 45 s it was still parsing transcripts line by line (`gui/usage_calculator.py`, `calculate_usage`); `~/.claude/projects` holds 28 GB. `GET /api/usage/accounts` answered in time.
- **fail direction:** loud (no answer), and a caller with a short bound reads no budget.
- **fixed when:** the default window is answered in seconds on this transcript store.

### B-394 — the desk sweep stops a desk whose background task is still running
- **state:** closed (2026-12-26). Desk sweep half fixed 2026-12-24 (`background-running`, `declared-waiting`, `subagent-running` in `_keep_reason`). Interim-ack half fixed 2026-12-26: `engagement.linked_reply()` now closes only on `ANSWER` entries (never on linked `FACT` or `QUESTION` interim notices), and `mandate_delivery.py` tells desks to use `FACT` for interim "started / working on it" notices and `ANSWER --re <ts>` only when done (headings-only boundary preserved; prose inside an `ANSWER` body is deliberately not parsed). Held by `test_b394_linked_fact_or_question_does_not_close_engagement` (`tests/unit/test_fleet_engagement.py`) plus sweep tests in `test_fleet_desk.py` and `test_fleet_state.py`.
- **reported:** 2026-12-22 by a consumer project's session, over the bus.
- **measured:** the reporter: a desk was stopped at 23:19 with `desk-quiet` while an apply-cycle run it had started in the background was going, and the run died with it (12 minutes of a build lost). Checked here: `_keep_reason` (`lib/set_orch/fleet/desk.py`) reads engagements, own open requests, state and last movement, and nothing about background tasks, child processes or declared focus. Also reported, not checked here: an interim answer "started" closed the engagement.
- **measured again 2026-12-24:** a consumer desk was stopped at 20:42:17, 349 s after its turn ended on `WAITING ON:` with two test shards in the background; found an hour later.
- **fail direction:** silent loss of running work.
- **fixed when:** a quiet desk with a live background task is kept, held by a sweep test; and an answer that only says the work started does not close its engagement.

### B-393 — a desk that went through `/clear` has no bus seat for the fleet, so a request to it fails `desk-not-ready`
- **state:** closed 2026-12-25: `seat_for` and `instructability` (`lib/set_orch/fleet/instruct.py`) now fall back across earlier `session_ids` recorded on the same mandate (preferring confirmed `live` over `unknown`, skipping `gone`), wired into `_agent_payload`, `_declared_payload`, `_descendants_payload`, and `POST /api/fleet/agents/{pid}/instruct` (`lib/set_orch/api/fleet.py`), plus thread-safe `_SEATS_CACHE` reads and fresh seat lookups in `_live_rows()`. Held by `test_b393_cleared_session_resolves_live_seat_from_earlier_mandate_session` (`tests/unit/test_fleet_instruct.py`), `test_b393_cleared_desk_resolves_to_live_seat_under_earlier_mandate_session` and `test_b393_instruct_route_resolves_cleared_session_via_mandate` (`tests/unit/test_fleet_desk.py`).
- **reported:** 2026-12-23 by this session, when two `set-fleet-ask` calls to one project were refused about two minutes apart.
- **measured:** the desk process was live for 8.5 hours and had finished a turn 8 minutes before. `/api/fleet/agents` gave its row `session_id` = the id after the clear and `seat: null`; `sac agents --json` listed its seat as `live` under the id from before the clear. Both ids stand in the mandate's `session_ids`. `_wait_for_seat` (`lib/set_orch/fleet/desk.py`) needs `row["seat"]`, so it waited 60 s and failed (engagements `e-ecd136f20252`, `e-a293cae71b0f`, `started=False`). The same text sent with `sac send … --to <the old seat>` was accepted for that seat. B-260 is the asker's side of the same id change; that fix does not cover the desk.
- **fail direction:** refuses loudly and delivers nothing. Auto-clear makes a cleared desk routine, so a project with a working desk looks unreachable.
- **measured again 2026-12-25:** two calls about 80 s apart to another project's desk failed the same way (`e-69a52b199bd6`, `e-6324b570cd71`, `started=False` in the log of the second). The listing gave the desk's row the id after the clear and `seat: null`; `sac agents --json` listed its seat `live` under an earlier id. `--batch` accepted the text, but only holds it until the desk counts as live or the daily flush.
- **not measured:** whether the two refused calls used up the hourly desk-start cap; a third project's request was refused with `autostart-cap` minutes later, although only one start by this session was reported as such.
- **fixed when:** a request to a desk that was cleared resolves to its live seat, held by a test in which the seat's session id is an earlier one of the mandate's `session_ids`.

### B-392 — `test_ac28_a_candidate_whose_change_was_archived_closes_on_the_next_scan` fails on main
- **state:** closed (2026-12-26).
- **reported:** 2026-12-22 by this session, while running the thread tests for another change.
- **measured:** `pytest tests/unit/test_threads_cli.py -k ac28` fails on an unmodified worktree of c1ddbf29: the scan reports `closed 0 · still-open 0 · hint 1` where the test expects `closed 1 · hint 0`. The test archives its change under the fixed name `2026-12-07-copper-kettle`; that the fixed date against today's session date is the cause is an assumption, not checked.
- **fail direction:** loud, a false test failure; `hint` is the intended behavior when an archive directory is dated on or before the record's reference date (`lib/set_orch/threads/trace.py:550-555`).
- **fixed by:** deriving `test_ac28`'s archive date prefix from `(datetime.fromtimestamp(NOW).date() + timedelta(days=1)).isoformat()` instead of `"2026-12-07"`. Measured: `tests/unit/test_threads_cli.py` + `tests/unit/test_threads_trace.py` went from 1 failed / 142 passed to 143 passed on `itldev1`.
- **fixed when:** the cause is named and the test passes on any day.

### B-391 — `set-glm --check` could become autonomous work in the project it was run in
- **state:** closed 2026-12-22, in the commit that adds this entry
- **reported:** 2026-12-22 by the owner („látom volt ami glm-et használt"), while the GLM callers were being listed.
- **measured:** the check ran `claude -p "Reply with ONE word: OK"` in the caller's folder with hooks and tools on and no time limit. One project's Stop hook answered the "OK" with its next OpenSpec task and "run it now without asking"; the probe then ran for over 97 minutes on `glm-5.3-flash`: 1133 model messages, 158 edits and several commits, in a project whose name `glm_read.deny` matches. Two earlier probes there had started the same way.
- **fail direction:** silent and unsafe: the caller sees a check that is still waiting, while an unreviewed model writes and commits.
- **fixed by:** the probe runs in a temporary folder with `disableAllHooks`, no settings sources, no tools, no MCP and a 90 s limit; `set-agy --check` also moved to a temporary folder. `test_the_check_cannot_become_work_in_the_project_it_is_run_in` and `test_a_check_that_gets_no_answer_ends_and_fails` both fail on the old launcher. Live after the fix: `set-glm --check` 2 s, `set-agy --check` 5 s.
- **not covered:** any other headless `claude -p` started inside a project still runs that project's Stop hooks.

### B-390 — the usage probes pass provider credentials on curl's command line
- **state:** closed 2026-12-25: `usage/glm.py`, `usage/astra.py`, `usage/client.py`, `usage/chrome_scan.py`, and `bin/set-usage` now pass `Authorization` / `Cookie` / `chatgpt-account-id` headers on stdin via `curl -H @-` (stripping `\r`/`\n` once for both curl and urllib), leaving zero credentials in argv. Held by `test_b390_usage_curl_transports_never_pass_credentials_on_command_line` (`tests/unit/test_usage_client.py`).
- **reported:** 2026-12-22 by this session, seen in a process sample taken for a cost analysis.
- **measured:** `lib/set_orch/usage/glm.py:183`, `usage/astra.py:161` and `usage/client.py:186` (and the session-cookie branch below it) build `-H "Authorization: …"` as a curl argument; `/proc/<pid>/cmdline` shows the value to every local user while the call runs, about once a minute from set-web.
- **fail direction:** silent: any process listing, log or transcript that samples the command line keeps a live key.
- **fixed when:** no credential is in the argument list (headers on stdin, `curl -H @-`), held by a test that inspects the argv each transport builds.

### B-389 — every idle set-core MCP server wakes about 100 times a second
- **state:** closed 2026-12-26: `mcp-server/set_mcp_server.py` now subclasses `FastMCP` as `_NoDocketFastMCP` and overrides `_docket_lifespan` to set/reset only the `_current_server` ContextVar without starting Docket or its Worker. Measured live on `mcp-server/.venv/bin/python mcp-server/set_mcp_server.py` (fastmcp 2.14.4) after `initialize` + `tools/list`: 12 tools listed, `delta_vcs=0` over `30.00 s` (`0.000/s`). Held by `tests/unit/test_kb_mcp.py` (including real-venv `Client(srv.mcp)` check) and reviewed `GO` via `set-verdict code-reviewer`.
- **reported:** 2026-12-22 by this session (cost analysis asked for by the user).
- **measured:** fastmcp 2.14.4 starts a Docket worker in `_docket_lifespan` for background tasks this server does not use. Two copies side by side for 30 s: as is 0.97 % CPU and 102 wakeups/s; with that lifespan replaced by an empty one 0.00 % and 0, both listing the same 9 tools. 14 servers were live.
- **fail direction:** cost only, about 1 % of a core per open session, for as long as it is open.
- **fixed when:** an idle server shows 0 voluntary context switches/s over 30 s and still lists 9 tools (now 12 tools with `fleet_*`).

### B-388 — nothing removes an `agy-sessions` record when its process is gone
- **state:** closed 2026-12-25: `bin/set-hook-agy-session` now prunes `<pid>.json` (plus `.hb-<pid>` and `.arm-warn-<pid>.txt`) on `SessionStart` whenever `/proc/<pid>` is gone or its readable `comm` is no longer `agy`, keeping live `agy` records and unreadable `comm` entries. Held by `test_b388_set_hook_agy_session_prunes_dead_pid_records_on_session_start` (`tests/unit/test_agy_harness.py`).
- **reported:** 2026-12-22 by this session (cost analysis asked for by the user).
- **measured:** 113 of 115 records in `~/.local/share/set-core/agy-sessions` named a dead pid, the oldest 12 days old; `bin/set-hook-agy-session` writes them and has no removal. Each auto-clear watcher new enough to read that directory starts at least two `jq` per record per minute: a replica of that prefix took 4.7 s of CPU with the records and 1.0 s without. Only the few watchers running the newer script pay it today; a restart or a reboot moves more of them to it.
- **fail direction:** cost only; it grows with every agy session ever started.
- **fixed when:** a record whose pid is dead (or is no longer an agy process) is gone after the next hook run, held by a unit test, and a live one is kept.

### B-387 — the fleet listing costs about 2 s of CPU per computation, and `GET /api/fleet/roster` about 3 s
- **state:** closed 2026-12-26: `roster.projects(live_session_ids=...)` now computes `running` counts in a single `_load()` call so `GET /api/fleet/roster` never calls per-project `roster.read()` / `session_log_index()` (measured on this machine: 47 projects dropped from 2.197 s → 0.021 s CPU); `fleet_agents()` builds `known` from its own `projects` instead of re-running `_known_roots()` / `discover_agents()`, `EngagementStore` caches read-only `_load_cached()` by `(mtime_ns, size, ino)` (locked writers still read uncached), `awaiting.open_decisions` caches parsed `tasks.md` by `(mtime_ns, size, ino)` without mutating cached `Awaiting`, and `capabilities.report_for_project` avoids inner-loop `Path` allocations (measured warm `fleet_agents()`: 0.897 s → 0.358 s CPU, under the 0.5 s bound). Held by unit tests (`test_fleet_roster_wiring.py`, `test_fleet_engagement.py`, `test_fleet_awaiting.py`) and reviewed `GO` via `set-verdict code-reviewer`.
- **reported:** 2026-12-22 by this session (cost analysis asked for by the user).
- **measured:** cgroup CPU around one request each: `agents` 2.0 s, `roster` 2.9 s, `now` 1.4 s, `idle-close` 1.0 s, `waiters` 1.0 s, `map` 0.9 s, the rest under 0.6 s (other requests ran at the same time, so these are upper bounds). set-web as a whole took 33 to 61 % of a core. Discovery, state and cache reads together were only about 0.3 s of the listing. `fleet_roster_projects` calls `roster.read()` per project, and each call re-reads the 448 kB roster file and re-scans the transcript index (`api/fleet.py`, `fleet/roster.py:438`).
- **fail direction:** cost and a slow screen (`the agent listing took N s to compute` warnings).
- **fixed when:** the roster route reads the file and the index once per request, and one listing computation is under 0.5 s of CPU on the same machine.

### B-382 — set-doctor's github/gh check reported an unreachable GitHub as "gh is not logged in"
- **state:** fixed 2026-12-13 (this commit): on a failed `gh auth status` the check asks whether api.github.com answers at all; no answer (or gh timing out) is a `warn` "the token could not be validated", an answer with a failing token stays `fail`.
- **reported:** 2026-12-13 by set-watchdog (finding `20b0b00eee4b3a6e`, doctor-delta on `github/gh`), dispatched to the set-core desk. Earlier the same finding opened and resolved by itself on 2026-12-08 (12:06 → 14:06, watchdog journal).
- **measured:** at 16:31 the doctor said fail; minutes later `gh auth status` was rc 0 both in a shell and under `systemd-run --user` (the watchdog's environment), so the token was never invalid. `HTTPS_PROXY=http://127.0.0.1:9 gh auth status` → rc 1, "The token in keyring is invalid" — gh itself reports an outage as a bad token, and `check_github` passed that on as a logout.
- **fail direction:** loud (false fail): it opened a watchdog finding and started a desk for a network blip. The fix moves only the no-answer case to `warn`; a reachable GitHub with a bad token still fails.
- **fixed when:** `tests/unit/test_doctor_github.py` — `test_unreachable_github_is_a_warn_not_a_logout` fails on the pre-fix body (measured: 2 failed / 2 passed), passes with it (4 passed).

### B-380 — `set-fleet-ask` could not reach a desk whose new seat is not in the pair's project room
- **state:** fixed 2026-12-08 (this commit): the send falls back to a room of two, as it did for `room` is required. Open on set-agent-comm's side: why the pair's room holds no member by that name.
- **reported:** 2026-12-08 by a consumer's session over the bus: three asks refused.
- **measured:** the refusal `send: nobody in "dm-…" is called 'set-core#…' — the room has: (nobody yet)`; the desk was started and its engagement closed as `send-failed`.
- **fail direction:** loud to the asker, but the started desk gets no request.
- **fixed when:** `tests/unit/test_fleet_ask_cli.py` sends in a room of two after that refusal.

### B-379 — the heavy-run gate let builds and type checks through and refused a single check
- **state:** fixed 2026-12-08 (this commit). A wrapper script that starts a suite inside is still not seen.
- **reported:** 2026-12-08 by a consumer's session over the bus.
- **measured:** `gate()` allowed `npm run -s check`, `npm run build`, `npx tsc --noEmit`, `npm run lint`, `npx next build`; it refused `node --test <one file>` and `npm run check:<name>` (the tokenizer split the name at `:`).
- **fail direction:** open — heavy work ran on this machine past the gate.
- **fixed when:** the cases above are held in `tests/unit/test_heavy_runs.py`.

### B-378 — a tree a script builds out of a project ran on this machine, as a project nobody opted in
- **state:** fixed in set-core 2026-12-08 (this commit); each building script still has to declare `git config set-core.heavy-project <name>`.
- **reported:** 2026-12-08 by two consumer sessions over the bus.
- **measured:** 87 local ledger entries in 24 h as `not opted in` or `not a git tree`; the sampled trees were repositories with an unregistered origin, so the origin lookup could not match.
- **fail direction:** safe for data (nothing left the machine), costly: the runs took the local slots.
- **fixed when:** a declared tree's run is recorded in the ledger under the source project on a host.

### B-377 — nothing removes a lane's worktree when the lane is merged, and files that exist only in that worktree keep the cleanup from removing it later
- **progress 2026-12-31** (change `merged-worktree-close`): `set-worktree` removes a merged, clean, quiet worktree, by hand (`close`) or every hour (`install-timer`, on this machine since 13:30). Measured: a dry sweep over 68 linked worktrees named one removable tree and kept a running service's; `close` removed it, its branch stayed, its one ignored file is in the kept folder. The reason two approved trees were refused the same morning: a cargo `target/` and a search index counted as files nobody can rebuild. Still open: a tree reached through a symlink is always kept. Closes when the timer has removed a lane merged in ordinary work.
- **state:** open, narrowed 2026-12-08. The project that runs the lanes fixed its own side the same evening (fleet engagement `e-575fc3d5c50a`, answered 19:47): its item-close command now moves the recordings and the handoff folder to a permanent place outside the worktree, compares checksums, links each recording back into the main checkout and removes the lane worktree; it keeps a lane that is not on the default branch, is dirty, has a process inside or holds an unknown ignored file. Its reason for the old state, in its own words: the coordinating session's rule was "No worktree with a take is removed", and internal recordings had no permanent place. Measured here after it ran: 20 lane worktrees gone, free space on `/` 11 G → 22 G (`df -h /`), 11 lane worktrees left (live, unmerged or newer). **Still open:** that close runs when a session closes its item, not at merge, so it depends on a session remembering it; the project asked whether the fleet can call a project's close step when a lane's mandate is done. And no tool of this machine closes a merged worktree, so every project that runs lanes writes the step itself; the second project (41 worktrees) has none.
- **reported:** 2026-12-08 by the owner, with the disk at 99 %: „túl sok a worktree ami nem szabdul fel?”, then „javitsuk meg a folyamatot hogy a merge utan torlódjenek a wt-k. miért nem törlődnek? meg hogy a wt-be biztos nem marad semmi hasznos”.
- **measured:** 2026-12-08 19:30, `git worktree list --porcelain` over every registered project: 103 linked worktrees, 26.9 G (`du -sxk` each). One project holds 38 of them, 18.6 G, created at about 78 lanes in 28 hours. In that project's session transcripts `git worktree remove` is typed by hand by the coordinating session, in batches (48 removals in two days, none in the last 3.5 hours before the measurement); no script, rule or hook of the project contains it (`grep -rE 'worktree (add|remove)'` over its rules, skills and scripts: no hit). 18 of its worktrees were merged into the default branch, clean and without a live session; their ignored recording folders held 66 mp4 files, 9.0 G, with no other copy, so the machine's cleanup script kept each tree (it removes a tree only when its ignored files that no command rebuilds are under 300 M and can be saved first). A second project holds 41 worktrees, 4.1 G, 32 of them unmerged.
- **fixed when:** in a project that runs lanes, a lane merged an hour ago has no worktree (`git worktree list` shows none whose HEAD is an ancestor of the default branch, clean, with no live session and no commit in the last hour), and no file that a document cites exists only inside a lane worktree. For the framework: the same check is one command a project can call from its merge step, or this entry says why it stays each project's own.

### B-376 — in the bounded mode a desk that already ended holds a cap slot for the hour, and a cap refusal drops the request
- **state:** open. Both are what the spec of `fleet-desk-autostart-bounds` says, so changing either is the owner's decision. The project he was waiting on is covered by `fleet_desk_autostart_exempt` (2026-12-08); every other project is not.
- **reported:** 2026-12-08 by a peer session over the bus, with the owner's words „inditsd […] sessiont ha kell de az a rendszer automata kellene mukodjon”.
- **measured:** by the reporter from the mandate store: three desks started 10:28:42–10:33:58, the first answered and was closed by the quiet sweep within minutes, and requests to its project at 10:59 and 11:13 were refused with `autostart-cap`, nothing delivered. Read in `lib/set_orch/fleet/desk.py`: `_recent_desk_starts` counts ended desks too, and `_refuse_past_cap` raises without queueing.
- **options:** (a) a new start for a project whose own desk already started inside the window takes no further slot; (b) a cap refusal holds the request and starts the desk when the oldest start leaves the window, and the refusal names that time. (b) starts a session for a stored request, which the bounded mode was built to prevent, so it needs its own age bound.
- **fixed when:** the owner has chosen, and a test shows a refused request reaching a desk without a manual step, or the refusal is kept on purpose and this entry says so.

### B-375 — `set-threads` is in `bin/` and in the capability guide but not in `install.sh`, so it is not on PATH and its own `setup` timers cannot be installed from a normal shell
- **state:** closed (2026-12-26).
- **reported:** 2026-12-08 by this session, while verifying the six finished changes before archiving them.
- **measured:** `for f in bin/set-*; do grep -qw "$(basename $f)" install.sh || echo …; done` lists `set-threads` (and `set-glm-review` before its fix) as absent from `install.sh` and absent from `~/.local/bin`; `command -v set-threads` returns nothing; `.claude/rules/capability-guide.md` advertises `set-threads scan/list/find/setup/eval` by bare name. The same scan also lists `set-cleanup`, `set-compare`, `set-context-report`, `set-fleet-roster`, `set-harvest`, `set-recovery`, `set-restart-services`, `set-router`, `set-sentinel-*`, `set-supervisor` — those belong to the retired engine or are run by path, and were NOT judged here.
- **fail direction:** quiet: a person or agent following the capability guide gets `command not found`, and nothing ever re-checks that a command the guide names is installable.
- **fix direction:** add `set-threads` to `install.sh`'s list (and link it); a doctor or unit check that every command named in `capability-guide.md`'s table is in `install.sh` would close the class.
- **fixed by:** added `set-threads` and `set-fleet-start` (also missing from `install.sh`) to `install.sh`'s `local scripts=(...)`, linked `~/.local/bin/set-threads` (matching `install_scripts`; `set-fleet-start` was already linked), and added `test_every_advertised_set_command_is_in_bin_and_install_sh` in `tests/unit/test_capability_index.py` (reusing `set_doctor.checks.installer_commands`) covering both `.claude/rules/capability-guide.md` and `docs/reference/capabilities.md`. Measured: `tests/unit/test_capability_index.py` + `tests/unit/test_set_doctor.py` passed on `itldev1`; both `command -v set-threads` and `command -v set-fleet-start` resolve in `~/.local/bin`.
- **fixed when:** `command -v set-threads` resolves after `install.sh`, and the check above lists no command that the capability guide names.

### B-374 — B-322 again: six commands added on 2026-12-06 were never linked into `~/.local/bin`, so in every consumer tree the rule-refresh and read-run hooks were silently skipped
- **state:** machine fixed 2026-12-07 13:1x by linking the six exactly as `install_scripts` does (`ln -sf <checkout>/bin/<name> ~/.local/bin/<name>`); `set-doctor --offline` → `install/commands` is `warn` (the 4 pip console scripts of B-229), not `fail`. **The structural hole B-322 left open for consumers is still open**, and this is its second instance in two days.
- **reported:** 2026-12-07 by set-watchdog (finding `877dcf55a8c2a5b7`, doctor-delta `install/commands` fail — the same fingerprint as B-322).
- **measured:** `set-doctor` → `FAIL commands 6 of 74 installer command(s) missing from ~/.local/bin: set-glm-read, set-glm-night, set-progress, set-hook-rule-refresh, set-hook-read-run, set-hook-post-tool`. `git log --diff-filter=A` puts all six on 2026-12-06 (`ee2859dc`, `3117e660`, `32e48be3`, `594158e5`, `552972cb`); all six are in `install.sh`'s `scripts=(…)` list, and `install.sh` was not re-run after them. set-core's own `.claude/settings.json` calls them as `"$CLAUDE_PROJECT_DIR/bin/<name>"` (B-322's fix), so set-core sessions were unaffected. Consumer trees get them from `set-deploy-hooks` as `command -v set-hook-post-tool >/dev/null 2>&1 || exit 0; exec set-hook-post-tool` (and the same for `set-hook-rule-refresh`), so in a consumer the hook exited 0 without running. That is quieter than B-322's 127.
- **fail direction:** open and silent: in consumer trees, rule edits did not reach running sessions and the read-run nudge, including the subagent hand-back of B-354, did not fire; the guard made the absence look like success.
- **fix direction (decided, not built):** nothing on this machine re-links `bin/` after a pull or a commit that adds a command, so every new command repeats this until a human or the watchdog notices. The next change that touches `install.sh` gives it an idempotent link-only mode (`install_scripts` alone) and runs it from a set-core `post-merge`/`post-commit` hook when `bin/` or `install.sh` changed. That keeps the doctor read-only and the watchdog a detector, not the repair path.
- **fixed when:** a commit that adds a command to `install.sh`'s list leaves `command -v <name>` resolving on this machine without a manual step; today's instance: `install/commands` is not `fail`, and the next doctor-delta tick passes `877dcf55a8c2a5b7`.

### B-373 — the commit gate blocks the owner's own dictation in a private repository on env-marker, where the family rule is to commit it as it is
- **state:** open, waiting for the owner's decision (it loosens a leak gate and changes `openspec/specs/env-leak-gate`).
- **reported:** 2026-12-07 by a consumer project's session over the bus.
- **measured:** by the reporter: 9 env-marker findings on a dictation saved under `docs/inputs/copilot/`, every remote private; not re-run here. Read in `bin/set-leakscan`: in staged mode only the public-only categories (the `inputs-dir` class among them) stop blocking for a private remote; env-marker still blocks.
- **recommendation:** in a repository whose remotes are private, env-marker findings in a file of a private-material class (`private_path_kind` is not None) are reported and do not block. Secrets, and every file outside those classes, block as now. No path-specific exception.
- **fixed when:** a test stages such a file with an env token in a private-remote repo and the commit passes, the same file blocks with a public remote, and a source file with the token still blocks.

### B-372 — a heavy run's failure cannot be traced to a tree afterwards: the run ledger records no tree or host directory
- **state:** closed (2026-12-26). `record()` and `run_heavy()` in `lib/set_orch/heavy_runs.py` now record both `tree` (`tree_name(project, root)`, added in B-421) and `host_dir` (`remote_dir(host, project, root)`) for remote runs and remote prepare failures; updated `openspec/specs/heavy-run-offload/spec.md`. Measured: `test_b372_ledger_records_tree_and_host_dir_on_remote_and_prepare_failure` and `test_b421_ledger_records_tree_name_for_worktree` in `tests/unit/test_heavy_runs.py` passed on `itldev1`.
- **reported:** 2026-12-07 by a consumer project's session: one lane's check came back with failing tests belonging to another lane's tree.
- **measured:** `ledger.jsonl` entries carry `at, project, where, wait_s, run_s, exit` only. The reported cross-over itself is **not reproduced**: `tree_name()` gives every worktree and clone its own host directory, and the host lists them separately. What runs of different trees do share there is the network and `/tmp` (untested as the cause). The same report: screen tests time out when several full checks share the host, so one slot may be too little weight for a suite that starts several browsers (not measured, not built).
- **fixed when:** a ledger entry names the tree and the host directory, so a reported failure can be matched to the run that produced it.

### B-371 — a heavy run's sync copies ignored files that live inside a submodule or a nested repository
- **state:** closed (2026-12-26). `ignored_list()` in `lib/set_orch/heavy_runs.py` now walks non-ignored subdirectories (pruning `.git` and outer-ignored dirs, failing closed via `onerror` and on broken nested `.git` with relative path named) and appends `git -C <nested> ls-files --others --ignored --exclude-standard --directory -z` exclude patterns for every submodule (`.git` file) and nested repo (`.git` dir); updated `openspec/specs/heavy-run-offload/spec.md`. Note: already-copied files on existing host copies must be cleaned once because `rsync --delete` preserves excluded paths. Measured: `test_b371_ignored_files_in_submodule_and_nested_repo_are_not_synced` and `test_b371_broken_nested_git_fails_closed_naming_directory` in `tests/unit/test_heavy_runs.py` passed on `itldev1`.
- **reported:** 2026-12-08 by the code review of B-370.
- **measured:** a scratch repo with a submodule and a nested repo, each ignoring its own `.env`: `git ls-files --others --ignored --exclude-standard --directory` in the outer repo prints nothing, and that output is the whole exclude list of `sync()` (`lib/set_orch/heavy_runs.py`).
- **fail direction:** open — a file the project ignores reaches the host.
- **fixed when:** a test with both shapes ends with neither `.env` on the destination.

### B-370 — a heavy run's sync copied an ignored file whose name holds a pattern character
- **state:** fixed 2026-12-08 (this commit). A name with `* ? [` or a line break is escaped; the list is read as bytes, so CR LF in a name is not folded.
- **reported:** 2026-12-07 by a consumer project's security review (code reading).
- **measured:** `.env[prod]` ignored by `.env*`, then `rsync --exclude-from=<git's list>`: the file arrived. After the fix the real-rsync test in `tests/unit/test_heavy_runs.py` copies none of the ignored names (163 passed), and a push to the macOS host's `openrsync` agreed. The only affected names in registered trees on 2026-12-08 were tool-state `.set/` folders under a `[locale]` route.

### B-369 — `set-run-heavy` trusts its prepare mark without the prepared files being there: a copy that lost `node_modules` is never prepared again
- **state:** closed (2026-12-26). All three criteria held: (1) `prepare()` and `_run_on_synced()` in `lib/set_orch/heavy_runs.py` now write an atomic companion manifest `<mark>.dirs` of non-empty `INSTALL_DIRS` (up to depth 8, failing closed on `find` errors and handling empty dirs cleanly) and `_prepare_ready()` / `_prepared_outputs_present()` verify every recorded dir is still present and non-empty (re-preparing once on legacy marks without `.dirs`, raising `TransportError` on ssh exit 255), cleaning up `.dirs` on mark reset and copy removal; (2) `host_only_ignored` + `--filter=P` (2026-12-08) keeps host install dirs during sync; (3) B-421 per-copy `flock` + `prep.lock` serializes concurrent prepares. Updated `openspec/specs/heavy-run-offload/spec.md`. Measured: `test_b369_*`, `test_b421_*`, and `test_a_sync_keeps_what_only_the_host_installed_and_still_deletes_what_the_tree_dropped` in `tests/unit/test_heavy_runs.py` passed on `itldev1` (and live-verified on `itldev1` migrating its legacy mark).
- **reported:** 2026-12-08 by a consumer worktree's session over the bus: an unattended lane blocked on `ERR_MODULE_NOT_FOUND` and a missing `tsc` on the host.
- **measured:** on the host the copy had no `node_modules` directory while `.set-heavy-prepared/<copy>` existed (mtime 05:03). `prepare()` (`lib/set_orch/heavy_runs.py`) returns early when the mark equals the key of lockfiles, prepare command and image; nothing looks at the copy. After `rm` of the mark the next run prepared and `node_modules/.bin/tsc` existed. The reporter says its `npm ci` died with a bus error (exit 135) around 05:03; why the files vanished is **not proven**. Two possible causes read from the code, neither reproduced end to end: (1) slots are per host and nothing locks a copy, so two runs from one tree can run `npm ci` in the same directory at once; (2) `sync()` runs `rsync --delete` and excludes only the ignored paths that exist locally (`ignored_list()`), so a tree with no local `node_modules` would delete the host's prepared one.
- **fail direction:** the runner reports the project's own command as failing; every later run from that tree fails the same way until the mark is removed by hand.
- **fixed when:** with a matching mark and the prepared output removed from the copy, the next run prepares again (a test); a sync from a tree without `node_modules` leaves the host's in place (a test); and two concurrent runs from one tree do not run the prepare at the same time (a test).

### B-368 — a session run in a scratch copy of a project overwrites that project's path in the bus registry, and `set-fleet-ask` then refuses the real project as `not-on-bus`
- **state:** closed (2026-12-26). Both sides now hold: `set-agent-comm` `2f84644` fixed the bus doctor to prefer `projects.json` paths, and `lib/set_orch/fleet/desk.py:enrolled_on_bus()` now falls back to checking the project's existing registered `root`'s `.claude/settings{,.local}.json` for the portable or legacy bus `SessionStart` hook (`\bsac\b.*\bhook\s+session-start\b|set-agent-comm/.*/hooks/session-start\.mjs`) when the bus doctor row points to a missing path with empty hooks (`DeskResolver` passes `root=root`). Measured: `test_b368_stale_bus_doctor_path_falls_back_to_registered_tree_session_start_hook` in `tests/unit/test_fleet_desk.py` (including verbatim portable hook and `DeskResolver` end-to-end) passed on the heavy-run host.
- **reported:** 2026-12-07 by this session, when a request the owner had asked to be sent again (B-330, to the `set-claude-handoff` desk) was refused.
- **measured:** `set-fleet-ask set-claude-handoff "<request>"` → `not sent — not-on-bus: set-claude-handoff is not enrolled on the bus`. `sac doctor --json --project set-claude-handoff` returns one row whose `path` is a directory under another session's scratch folder (`…/scratchpad/rwt/set-claude-handoff-<sha>`), with all four hook lists empty and `beat` 2026-12-06T12:35. That directory no longer exists. The project's real tree (from set-core's `projects.json`) has the `sac hook session-start` entry in `.claude/settings.json`; its hook command carries the seat name, so a session started in any copy of the tree registers as the project. In the bus registry, 68 of 228 agent rows name a `project` path that does not exist, 10 of them under `/tmp`, and 1 of those 10 is a registered project.
- **fail direction:** false absence — a wired project reads as not enrolled, the request is refused, and the advice printed (`sac install` in the project) would be run on a project that is already installed. A `--batch` request is accepted and held, so it may meet the same refusal at the hand-over.
- **2026-12-08:** measured again at 12:07, unchanged (same row: the path does not exist, four empty hook lists, `beat` 2026-12-06T12:35). The batched B-330 request went from `held` to `open` at 09:00 with no desk to take it. On the owner's choice (relay answer "Előbb B-368 javítás") the bus side was asked through `set-fleet-ask set-agent-comm` to repair the row and to decide the mechanism (engagement `e-a7234086fcb8`). set-core's half is not started.
- **2026-12-08, bus side answered (set-agent-comm `2f84644`):** the one row was repaired by hand, and a path that set-core's `projects.json` names, and that exists, now wins over a recorded one; the doctor resolves the same way. Measured here at 12:11: `sac doctor --json --project set-claude-handoff` → the path is the registered tree, `verdict` ok, four hooks, no problems; a direct `set-fleet-ask set-claude-handoff` right after was sent and started a desk. NOT measured here: that a stale row of a listed project reads correctly without a repair (their claim, their tests). Still open on this side: no set-core test holds such a row, and by their count 78 of 247 doctor rows resolve to a missing directory (now named in `problems`).
- **fixed when:** with a registry row for a registered project pointing at a path that does not exist, `set-fleet-ask <project> "<request>"` is not refused as `not-on-bus` when the project's registered tree has the session-start hook (a test with such a row); and on the bus side a registration from a path that is not the agent's known tree does not replace it, or the doctor resolves a registered project from its tree.

### B-367 — the auto-clear watcher reads the project's worktree list once, at its start: a session in a worktree created later is never cleared, although the keep-going hook tells it "the auto-clear watcher clears this session"
- **state:** closed 2026-12-08 17:23. Fixed in the package by `set-claude-handoff` `1a79ef8` (the watcher lists the worktrees on every pass; `test/watcher-worktrees.test.mjs` adds a worktree after the first pass and sees its session evaluated; a dry run no longer sends Escape). Deployed here in two steps: this tree in `9d6a0cec` (watcher restarted 12:21), then `clear-gate.mjs` and `watch-auto-clear.sh` copied from that commit's blobs into the 44 other project trees that hold a copy (each checked with `git hash-object` against `git rev-parse 1a79ef8:templates/<file>`, 44 of 44 equal) and the 43 other watcher services restarted at 17:23:22, at the owner's word („1", after asking whether a restart wakes sleeping sessions). Proof on the reported case, from that project's `auto-clear.log`: two lane sessions in worktrees created after that watcher's previous start, at 438 k and 428 k tokens with a written handoff, had no verdict line before; at 16:23:28Z and 16:24:11Z the new watcher logged `FIRE … /clear … trigger=size` for both, and a minute later each worktree held a new session whose transcript was being written. Measured before the restart, to answer the owner's question: of 23 live sessions in those trees none was idle 48 minutes or more above a floor, and after the restart the 43 logs hold no `NUDGE`, no `compact` and no other `FIRE`. Not changed: `keep-going.mjs` is older than the package's in 31 trees (the old hooks import nothing the new gate lacks, checked by name); and a watcher types `/handoff` into a session idle 48 minutes or more at 300 k or above on any pass, restart or not, with no upper bound on the idle time while `idleCompaction` is off.
- **reported:** 2026-12-07 by the owner, with a screenshot of a lane session that had written its handoff and stopped: „auto handoff utan clear kellene megis dontesnek feldobta".
- **measured:** `watch-auto-clear.sh` builds `WORKTREES` from `git worktree list` before its main loop and never again (lines 372-376 of the deployed copy). The watcher process had started at 09:09:35; the session's worktree was created at 15:23:39. The tree's `auto-clear.log` held only the gate's `arm` lines for the session, no verdict of the watcher, while `keep-going.log` said `context 414953 ≥ 400000 and the handoff is armed — waiting for the auto-clear`. A second instance started in `--dry-run` at 16:34:41 logged verdicts for five lane sessions the running instance had never logged. Over all 43 running watchers: one was affected, with 7 worktrees created since its start and 5 live sessions in them.
- **fail direction:** absence, silently, and against a promise: the session is told the watcher will clear it and waits at 414 k tokens; nothing clears it and nothing says so.
- **fixed when:** the watcher lists the worktrees on every pass (or when the list's source changes), and a test creates a worktree after the watcher's first pass and sees its session evaluated.

### B-366 — a session that stopped for the auto-clear was re-asked as a wait on the user, posted as a continuation decision, answered by the auto-answer and woken in its 414 k context
- **state:** closed 2026-12-07 in `756bd981`, narrowed the same day after a `sonnet` review of that commit (2 critical, 3 warnings; the commit that changes this line). `wait_detect.awaiting_clear` claims the clear only when all of this is measured in the session's own tree (`<cwd>/.set/handoff`, no parent searched): no `NEED INPUT:` line in the turn; `.context-tokens-<session8>` at or above `question_relay.clear_floor_tokens` (400000, `0` disables) and counted in the last 300 s; `.written-<session8>` at most 600 s old (both windows are the clear gate's own); `.watcher-alive` touched in the last 180 s; none of `.no-autoclear`, `.no-autoclear-<session8>`, `.excluded-<session8>`. Then the wait detector records `SELF` without a classifier call and the continuation carrier posts nothing. Anything else, an exception included, is judged as before. Proof: `tests/unit/test_awaiting_clear.py`, 25 tests; 99 pass with the existing wait-detect and continuation tests on the heavy-run host; four mutations each fail two named tests (both guards removed; the `NEED INPUT:` check removed; the watcher heartbeat check removed). **What the first version got wrong, kept:** it returned before the `NEED INPUT:` line was looked at, so a real question over the floor would have been dropped (the B-293 loss through a new door); it accepted a handoff up to 30 minutes old, which the gate calls stale after 600 s, so a session could be left with nobody to move it; and it did not ask whether any watcher would clear the session. **Still true:** the FIRST stop of such a session, before its handoff is written, can still be re-asked once; and in a tree no watcher passes (B-367) the turn is judged as before, so the measured case is prevented only where the watcher is alive.
- **reported:** 2026-12-07 by the owner, same message as B-367.
- **measured:** the session's transcript and the relay's logs, one minute: 16:30:21 the turn ends ("…I'm ending the turn here"); 16:30:26 `wait detect: the turn ended waiting on the user; asking for a re-ask`; 16:30:31 the keep-going hook asks for the handoff ("Context is at 414014 tokens (limit 400000) … Then end your turn — the auto-clear watcher clears this session"); 16:30:40 the handoff is written and the turn ends; 16:30:44 `question relay continuation: handed over as relay-d036f0bf-53258186; waiting`; 16:32:00 `continuation: waking the session with the channel answer (written by the auto-answer)`, and the session resumes the work in the same context. The owner interrupted it and cleared it by hand.
- **fail direction:** act, against the purpose of the stop: the one session the limit had just stopped was sent back to work at 414 k tokens, and the owner got a decision to make that no mechanism needed.
- **also true, not changed:** in a project with no watcher such a session now stays idle after its handoff, as it did before the continuation carrier existed. And B-367 is why the clear did not come in this case even though the watcher was running.

### B-365 — the fleet unit test files hang when they run in one pytest process; each file alone finishes in seconds
- **state:** closed (2026-12-26). Root cause isolated by bisect: `tests/unit/test_fleet_owner_provider.py::test_recover_hands_the_environment_to_the_start_it_performs` called `monkeypatch.setattr(owner_mod.scopes, "get", ...)` and `"is_gone"` on the PEP 562 `__getattr__`-delegating `set_orch.fleet.scopes` package; on teardown `monkeypatch` wrote the original `_systemd.get`/`_systemd.is_gone` into `scopes.__dict__`, permanently shadowing `__getattr__` so the immediately following `test_fleet_owner.py` bypassed its `scopes_backend` patches, failed 4 recovery tests, and hung calling real `systemctl`. Fixed structurally in `lib/set_orch/fleet/scopes/__init__.py` via `_ScopesModule(types.ModuleType)` forwarding `__setattr__`/`__delattr__` (tracking forwarded deletes per backend so `unittest.mock.patch.object` and `monkeypatch.delattr` restore cleanly too), updated `test_fleet_owner_provider.py` to patch `scopes_backend` directly, and added `test_b365_patching_scopes_module_does_not_shadow_backend_delegation` in `tests/unit/test_fleet_owner.py`. Measured: full `tests/unit/test_fleet_*.py tests/unit/test_files_api.py` (2405 tests) finished in one process in 35.7 s on the heavy-run host (0 hangs, all `test_fleet_owner*.py` passed; 1 unrelated pre-existing failure in `test_fleet_discovery_platform.py`); local full-glob run omitted per the heavy-run-offload rule (the triggering pair `test_fleet_owner_provider.py` + `test_fleet_owner.py` passed).
- **reported:** 2026-12-07 by this session, while testing B-363.
- **measured:** `pytest tests/unit/test_fleet_*.py tests/unit/test_files_api.py` in one process: on the owner's machine the process sat 11 min 23 s in state `S`, 1.6 % CPU, `/proc/<pid>/wchan` = `pipe_read`, with one child, `[systemctl] <defunct>`, the pipes it read held open only by itself (stopped by PID); on the heavy-run host the same command ran into `timeout 420` (exit 124). The same 85 files run one by one under a 90 s limit: every file finished, the slowest in 7 s; 2153 passed, 5 failed (B-364). NOT measured: which test it is, whether the committed code hangs the same way (the run with the files at `HEAD` was done only for the three files with red tests), and what the real `systemctl` call asked the machine to do.
- **fail direction:** hang, with no result: the suite cannot be run as one command, and a unit test reaches the machine's real service manager.
- **fixed when:** the test is named (bisect the file list under a timeout), it starts no real `systemctl`, and the glob finishes as one process on this machine and on the host.

### B-364 — five fleet unit tests fail on the committed code
- **state:** closed (2026-12-26). The three `test_fleet_owner_provider.py` tests already passed at HEAD; updated the two remaining stale fixtures/expectations: `tests/unit/test_fleet_api.py::test_a_rename_carries_the_record_and_the_layout` now expects the `"agent_order": 0` key added to rename carry counts, and `tests/unit/test_fleet_discovery.py::test_a_recorded_origin_outranks_ancestry_and_says_which_it_is` adds `session_log = None` on its `_A` stand-in. Measured: `test_fleet_api.py`, `test_fleet_discovery.py`, and `test_fleet_owner_provider.py` passed on `itldev1`.
- **reported:** 2026-12-07 by this session, while testing B-363.
- **measured:** `tests/unit/test_fleet_api.py::test_a_rename_carries_the_record_and_the_layout` (the rename answer carries an `agent_order` key the test does not expect); `tests/unit/test_fleet_discovery.py::test_a_recorded_origin_outranks_ancestry_and_says_which_it_is`; `tests/unit/test_fleet_owner_provider.py`: `test_a_recovery_resumes_on_the_provider_the_session_was_started_on` (asserts `resume_argv[-4:] == ["--setting", "x", "--model", "glm-4.6"]`), `test_a_start_naming_a_provider_resolves_it_on_the_owner_s_side`, `test_a_start_naming_nothing_does_not_resolve_at_all`. Run on the heavy-run host.
- **fail direction:** red tests that hide the next real failure in those files.
- **fixed when:** each of the five is either updated to behaviour that changed on purpose or its code is repaired, and the three files are green.

### B-363 — the dashboard's agent listing is seconds of CPU, was computed once per poll with no limit on how many ran at once, and the service saturated: the fleet page showed "Looking for agents…" and no question relay
- **state:** closed 2026-12-07, in the commit that adds this entry. The route shares one computation between the polls that arrive while it runs and reuses the answer for `fleet_listing_cache_s` (2 s); a project's servable checkouts are reused for `fleet_checkouts_cache_s` (30 s). The uncached function stays for the desk resolver and the takeover watch. Proof on the live service after a restart: three listings took 2.41 s (cold), 0.33 s, 0.32 s; over a 25 s window with a poll every 4 s the service used 41 % CPU; the fleet page loaded and its Question relay panel listed the 2 waiting questions with their options (looked at in a browser). Tests: `tests/unit/test_fleet_listing_cache.py`, 9 tests, among them six polls arriving during one computation. **After a `sonnet` review of `3230e3e1` (0 critical, 4 warnings), same day:** a request on the fleet router that is not a read marks the fleet changed before and after its handler, and a listing that started before the mark is not reused (the page's reload after a start could get the list from before it); `?fresh=1` computes now, and the idle close uses it because it stops agents by the answer; a checkout enumeration git could not complete is returned and not kept; a poll waits at most 20 s behind a running computation. Four mutations (generation check, incomplete answer kept, re-check under the lock, the damaged-config rule of B-357) each fail one or two named tests. Left as they are, by choice: a new worktree is missing from `checkouts` for up to 30 s (it only routes a click; the file endpoints ask the verdict fresh), and a computation that raises is not shared with the polls waiting behind it.
- **reported:** 2026-12-07 by the owner: „nem latom a kerdest a question relay felületen valam inem OK", then „most már 3 düöntéset sem latok".
- **measured:** `/api/fleet/question-relay` answered in 0.24 s with 2 waiting, and the four forum posts existed on Discord, unarchived; `/api/fleet/agents` took 24.4 s. The service process was at 160 % CPU, 58 min of CPU in 35 min of wall time. A profile of one listing in a separate process: 2.51 s, of which `_servable_checkouts` 1.90 s — 152 projects, 152 `git worktree list` calls, 3935 start-location verdicts (a worktree that is on the bus counts as a project and lists every worktree of its repository again). The page waits for this listing before it draws anything, the header's relay panel included.
- **the pattern that was WRONG:** the first reading was "the restart of the service at 15:11 broke it". The earlier instances' own totals say otherwise: 09:15-14:02, 147 min of CPU in 287 min (51 %); 14:02-15:11, 80 min in 69 min (116 %). It was saturated before that restart; live agents had grown from 7 to 12 that hour.
- **fail direction:** absence, silently: the page says discovery has not answered, the relay's waiting questions are not shown, and nothing reports that the listing takes longer than its poll interval.
- **fixed when:** a listing answers in under 2 s with a dozen agents and 150 projects, and the service's CPU stays under one core while pages poll (done; the route also logs a WARNING when one computation takes over 5 s).

### B-362 — an answer the auto-answer decider wrote reaches the asking session with no mark of who wrote it, so the session records it as the owner's decision
- **state:** closed (2026-12-26). (1) `auto_answer_worker._write_answer()` now writes `reason` (tier, note, source via `_answer_reason()`) alongside `by: "auto-answer"`, `question_relay.collect_sources()` formats `[via auto-answer — <reason>]` on both hook and backfill delivery paths, and `question_relay.is_auto_answer_text()` keeps decider replies with reasons excluded from `state._human_entry_epoch` and `auto_answer._answers_in_result`; (2) `auto_answer.exclusion()` now checks `_is_owner_decision(question.text)` (owner's call / contract or rule change in EN and HU, regardless of whether the chosen option is consent) and forwards with `"owner decision required"` unless covered by a taught rule. Updated `openspec/specs/agent-question-relay/spec.md` and `openspec/specs/fleet-auto-answer/spec.md`. Measured: `test_b362_*` in `tests/unit/test_question_relay.py` and `tests/unit/test_auto_answer_worker.py` passed on `itldev1`.
- **reported:** 2026-12-07 by the owner („nem latom a kerdest a question relay felületen valam inem OK"), after this session told him a register entry was closed by his decision.
- **measured:** this session asked one question at 15:12:06 (`relay.log`: `1 question(s) handed over as relay-302088ed-b3678577`). `auto-answer.log`: `15:12:39 fork — 1 answered, 0 refused`, `15:12:42 ask via fork — Q1=allowed`, `15:13:39 window over — 1 written`. The tool result the session received read "Your questions have been answered: …" followed by the option's label, with no word that the decider had chosen it. The session then wrote "closed by the owner's decision" with the label as a quote of the owner into the bug register, a task list and a pushed commit message (`e60f1471`). The Discord forum post was deleted 1 second after the question ended (`discord/posts/relay-302088ed-b3678577__Q1.json`: `archive_result: deleted`), so nothing was left for the owner to find.
- **also measured:** the question asked the owner to decide a change of contract, and its register entry said "the owner's call". The decider allowed it.
- **fail direction:** act, with false provenance: a decision is attributed to the owner, in his own quoted words, in committed files. The first round the same hour shows the other case: the owner answered three questions himself from the dashboard, and those answers arrived as "The user answered: …".
- **fixed when:** an answer the decider wrote carries that fact in the text the session receives (who answered, and the reason), with a test on the delivered text; and a question whose text says the decision is the owner's own (a contract, a rule) is forwarded, not answered. Until then a session that needs the owner's own word puts `[no-auto]` into the question.

### B-361 — "the main session never gets the hand-back notice" passes without the guard it names
- **state:** closed (2026-12-26). `test_the_main_session_never_gets_the_hand_back_notice` in `tests/unit/test_read_run.py` now points `rr.agent_transcript` at `world.transcript` (400k tokens), exercising the `if agent and out is None:` guard at `lib/set_orch/read_run.py:733` (verified by code reading + Sonnet review that removing `agent and` fires the notice on the first `Edit`). Measured: `tests/unit/test_read_run.py` passed on `itldev1`.
- **reported:** 2026-12-07 by a `sonnet` review of `eee143f8` (`set-verdict code-reviewer`), read back here before entering.
- **measured:** by reading, not by a mutation run: `lib/set_orch/read_run.py:733` calls the bound only `if agent and out is None`, but with `agent and` removed `agent_transcript()` still returns `None` for the event `tests/unit/test_read_run.py:582` fires, so the test stays green. The same review found no behaviour defect in the subagent bound.
- **fail direction:** none today; a later change that makes a main-session event resolve to a transcript would pass this test and tell main sessions to hand back.
- **fixed when:** the test's main-session event carries a path to a large transcript, and removing `agent and` makes it fail.

### B-360 — the watchdog's dispatch holds back only `not-on-bus`, so an `autostart-cap` or `autostart-off` refusal is sent again on every tick
- **state:** closed (2026-12-26). `STATIC_FAILURE_HOLDS` in `lib/set_orch/fleet_watchdog/dispatch.py` now holds `autostart-cap` for `AUTOSTART_CAP_HOLD_S` (1 h) and `autostart-off` while `fleet_desk.autostart_mode(get)` remains `off` (or unchanged from the mode recorded at refusal, up to 6 h), releasing immediately when `fleet_desk_autostart` leaves `off`; `fleet_desk.autostart_mode(get=local_config.get)` accepts an explicit getter. Measured: `test_b360_autostart_cap_is_held_for_an_hour_not_retried_every_tick`, `test_b360_autostart_off_is_held_until_autostart_mode_changes`, and `test_static_failure_reads_the_code_inside_the_text` in `tests/unit/test_fleet_watchdog.py` passed on `itldev1`.
- **reported:** 2026-12-07 by the same review; the two code spots re-read here.
- **measured:** by reading: `STATIC_FAILURES = ("not-on-bus",)` (`dispatch.py:33`) is the only reason `holdback` keeps for six hours (`dispatch.py:133-136`); a failed send does not raise the daily counter. Not observed on a running timer.
- **fail direction:** act, repeatedly: the B-266 loop again, one failed engagement per tick, and the watchdog competes with agents for each freed start of the hour.
- **fixed when:** both reasons are held back (the cap for about an hour, the off switch until the mode changes), with a test that a second tick after either refusal sends nothing.

### B-359 — a batched request that no desk takes counts against its asker's five open requests, and the cap refusal recommends `--batch`
- **state:** closed (2026-12-26). `EngagementStore.open()` in `lib/set_orch/fleet/engagement.py` now uses `_counts_against_bound()`, which excludes unclaimed released batched requests (`hold_mode is not None`) and unclaimed room-adopted requests (`source == "room"`) in state `open` with no `desk_seat`/`desk_label`/`desk_mandate`; once a desk claims a request it counts against the bound as before. Updated `openspec/specs/request-batching/spec.md`. Measured: `test_b359_six_unclaimed_released_batched_requests_do_not_block_direct_request` and `test_b359_unclaimed_room_adopted_requests_also_do_not_block_direct_request` in `tests/unit/test_fleet_ask_batch.py` passed on `itldev1`.
- **reported:** 2026-12-07 by the same review; re-read here.
- **measured:** by reading: a held engagement is outside `LIVE_STATES` (`lib/set_orch/fleet/engagement.py:51`), a released one is `open` and inside it; in the bounded and off modes the takeover starts no desk for it (`lib/set_orch/fleet/takeover.py:684-688`), so it stays `open` until that project's desk happens to be live. The asker's bound counts `LIVE_STATES` (`engagement.py:318-326`). Not reproduced end to end.
- **fail direction:** refuse, far from the cause: after five such requests every `set-fleet-ask` of that agent answers `bound`, also to a project whose desk is live.
- **fixed when:** an unclaimed released request does not count against the bound (or the hold is not released while no desk is live), with a test of six batched requests followed by one direct request to a live desk.

### B-358 — a desk start the agent owner may have carried out is removed from the record when the client gives up, so it does not count toward the hourly cap
- **state:** closed (2026-12-26). Measured in `lib/set_orch/fleet/ownerd.py:1100-1115`: once `ownerd` reads the request line, `dispatch()` runs `asyncio.to_thread(self.owner.start, ...)` to completion even if the client disconnects, hitting `BrokenPipeError`/`ConnectionResetError` only on `writer.write`/`writer.drain`. `OwnerClientError`/`OwnerUnavailable` now carry `sent: bool` (`False` on failed connect, pre-flight `health` errors, and explicit refusals; `True` on post-connect socket errors/EOF and `unparseable-response`), `fleet_mandate._start_desk` propagates `maybe_started`, and `DeskResolver.resolve()` removes the mandate only when `not exc.maybe_started`. Held by `test_b358_start_failure_after_send_keeps_mandate_for_hourly_cap` (`tests/unit/test_fleet_desk.py`) and `test_the_desk_start_maps_the_owner_s_answers` (`tests/unit/test_fleet_api_engagements.py`).
- **reported:** 2026-12-07 by the same review.
- **measured:** by reading: `lib/set_orch/fleet/owner_client.py:104-115` raises `OwnerUnavailable` on a socket error after the request was sent and `OwnerClientError` on an unparseable answer; `lib/set_orch/fleet/desk.py` removes the mandate on `StartFailed` and on `LabelHeld`. NOT measured: whether the owner finishes a start after its client has gone.
- **fail direction:** act: such a desk runs without a mandate and is invisible to the cap.
- **fixed when:** it is measured what the owner does with a start whose client disconnected; if it completes, the record is removed only when the start certainly did not happen (a failed connect, an explicit refusal).

### B-357 — a damaged machine config file reads as "unset", which turns `fleet_desk_autostart off` and a cap of `0` into the bounded default
- **state:** closed 2026-12-07 16:22 by the owner's own answer, in the commit that changes this line. Asked again with `[no-auto]` in the question, he answered „javitsd meg" from the dashboard (`fleet api: own answer to 8ed-99d06e4a`; `auto-answer.log`: `never auto-answered: marker [no-auto]`). This session's reading of "fix it": fail closed. A machine config file that exists and cannot be read now means `off` and a cap of 0, unless the mode was read from the environment, and the refusal names the file; a missing file is still the bounded default. Spec scenarios added to `fleet-desk-autostart-bounds`. Proof: three tests in `tests/unit/test_fleet_desk.py`; with the rule removed two of them fail (2 failed, 116 passed), with it 118 pass. **History, kept:** commit `e60f1471` had closed this "by the owner's decision" with „Maradjon bounded" quoted as his words; that answer was the auto-answer decider's (`15:12:42 ask via fork — Q1=allowed`, `15:13:39 window over — 1 written`), corrected in `801577e3`. See B-362.
- **reported:** 2026-12-07 by the same review; re-read here.
- **measured:** by reading: `local_config._read_value` returns `None` for an unreadable or invalid file (`lib/set_orch/local_config.py:74-81`), and `autostart_mode()` / `autostart_max_per_hour()` in `lib/set_orch/fleet/desk.py` read `None` as `bounded` and 3. `local_config.machine_file_state()` can tell `unreadable` from `absent`; neither function asks it.
- **fail direction:** act, bounded: an owner who switched desk starts off gets up to 3 an hour from fresh requests until the file is repaired. Not the unbounded mode.
- **fixed when:** the spec says what an unreadable file means, and a test with a damaged file and `off` written in it shows the chosen answer.

### B-356 — the hourly desk-start cap could be passed by requests sent at the same moment: the count and the record of a start shared no lock
- **state:** closed 2026-12-07, in the commit that adds this entry. The cap is decided again under a process-wide lock, immediately before the mandate is recorded (`_START_LOCK`, `_refuse_past_cap` in `lib/set_orch/fleet/desk.py`). Proof: `test_bounded_two_requests_at_once_cannot_both_pass_the_cap` holds two requests at the bus check until both have read a count of 0, cap 1; with the recount removed it fails (1 failed, 94 passed), with it 95 pass, on the heavy-run host. In the same commit: the two refusals are stored as themselves instead of `start-refused`, the unit tests no longer read the machine's cap, and the "declared mandates do not count" test now creates declared desks (it fails when the `source == "start"` filter is removed).
- **reported:** 2026-12-07 by a `sonnet` review of `60e579e9` (`set-verdict code-reviewer`), as its one critical finding.
- **measured:** by reading, then by the test above: between the count and `mandates.create` ran a bus doctor subprocess (up to 20 s) and the trust read, and the route is a sync handler run in worker threads (`lib/set_orch/api/fleet_mandate.py`).
- **fail direction:** act: the spec scenario "at most three desks are started" did not hold for requests sent together, which is the shape of the storm the cap was built for.
- **fixed when:** the two-thread test fails without the recount and passes with it (done).

### B-355 — 5 of 18 deployed copies of the model-routing rule still send hard fixes and the coordinating session to Opus, a day after the no-Opus decision
- **state:** closed 2026-12-07 14:03, with the owner's yes over the question relay. Every one of the 18 deployed copies matched some revision of the template byte for byte (sha256 against the template's git history), so the five stale files were replaced with the current template (`eee143f8`) and nothing else in those trees was touched: a full `set-project init` was NOT run, because all five trees had uncommitted work (2 to 82 files), one had a live session, and B-144 (the dry run is not dry) is open. After: the same grep prints 0 of 18; each tree shows exactly one more modified file. The five files are uncommitted there; committing is each project's own step.
- **reported:** 2026-12-07 by a peer session over the bus, as "set-core's deployed rule still routes to opus and allows opus for verdicts". Checked before entering: the template is clean, the stale thing is the deployed copy.
- **measured:** over the project registry, `grep -E '^\|.*\| *`opus`'` on each `.claude/rules/set-model-routing.md`: 18 projects have the file, 5 have a table row whose model is `opus` (in the reporter's tree: line 13, "a hard or cross-cutting fix, design, the session that coordinates"). The same pattern on `templates/core/rules/model-routing.md`: 0.
- **fail direction:** act, against a stated decision: a session in one of the five trees that follows its own rule picks the one model the owner cannot reset.
- **fixed when:** the same grep over the registry prints 0 of N. The repair is a re-deploy of the rule (`set-project init`, `--dry-run` first) in the five trees, which writes into other projects and is the owner's call; a running session keeps the old text until the rule-refresh hook delivers the new one.

### B-354 — long-running `general-purpose` subagents start at about 83 k tokens and grow to 400-500 k: 36 runs that grew past 200 k are 63 % of a day's subagent spend
- **state:** open, first measure shipped 2026-12-07: the read-run hook tells a subagent whose own context reaches `read_run.agent_bound_tokens` (200000) to finish its step and return a report (change `read-run-nudge`, tasks 5.1-5.4; live-proved with a lowered bound). A notice is an instruction, not a constraint: task 5.5 measures whether the grown runs fell.
- **reported:** 2026-12-07 by this session, while answering the owner's question about the 09:00 bar of the fleet's token chart („ez nagyon gáz").
- **measured:** a script over 24 hours of `subagents/*.jsonl` with their `.meta.json` (agent type, model), requests de-duplicated by message and request id: 179 transcripts, 166.4 M price-weighted tokens on top of the 399 M of the main sessions. By type: `general-purpose` on Sonnet 74 runs, 3237 requests, 86.1 M (52 %); `general-purpose` on Fable 7 runs, 543 requests, 26.6 M (16 %); `fork` 2 runs, 9.2 M; `general-purpose` on Opus 4 runs, 9.1 M; reviewers and the rest below 8 M each. Median first request: `general-purpose` 83-88 k, `security-reviewer` 57 k, `code-reviewer` 39 k, `Explore` 18 k. The eight costliest runs made 105 to 172 requests each and peaked at 362-499 k.
- **the pattern that was WRONG:** the first version of this entry said a subagent "inherits its parent's context". Measured: 0 of 179 runs made their first request above 150 k (the two `fork` runs started at 145 k). The cost is growth, not inheritance: 36 runs started small and grew past 200 k (104.0 M, 63 %); 143 runs stayed at or below 200 k (62.3 M, 37 %). The 271 k and 407 k averages of the quarter-hours came from such grown runs.
- **also seen, not followed up:** 17 of the runs were on Opus (the general-purpose worker, a plugin's plan agents, two video agents, an adversarial reviewer) inside the 24 hours that include the day of the owner's no-Opus decision.
- **fail direction:** cost, silently. A worker subagent of 150 requests re-reads its own growing context on every request, exactly as a main session does, and nothing clears or bounds it.
- **fixed when:** it is known from the parents' transcripts which skills or briefs start the 100-request `general-purpose` workers; a rule or a hook bounds a worker (a request count or a context size after which it hands back); and the `general-purpose` start is measured against the 18-39 k of the narrow agent types for the same project.

### B-353 — a fleet desk's first request carries 53 k to 142 k tokens of context (median 90 k) before it has read its request
- **state:** open.
- **reported:** 2026-12-07 by this session, same measurement as B-354.
- **measured:** the first request of each of the 25 desk sessions started after 09:00 on 2026-12-07, input + cache write + cache read: minimum 53 k, median 90 k, maximum 142 k tokens. All were lean starts (4 or 5 plugins disabled, 4 MCP servers denied, per the agent owner's log). In the quarter-hour 09:00 to 09:15 thirty desk sessions made 255 requests at 120 k average context: 30.5 M raw tokens, 47 % of that quarter-hour's price-weighted spend.
- **not measured:** what the 90 k is made of per project (instruction files, tool and skill listings, the mandate text, the bus history a desk reads first).
- **fail direction:** cost. Every later request of the session re-reads the same start.
- **fixed when:** the parts of one desk's first request are measured, and a desk's first request is below a stated bound in the heaviest project; `set-doctor`'s start-load line counts characters of instruction files and does not see this number.

### B-352 — the fleet starts one desk per waiting request by itself, with no age bound and no switch: a restart of the services re-started 14 desks in four minutes for requests 13 to 18 hours old
- **state:** closed 2026-12-07 by change `fleet-desk-autostart-bounds` (tasks 1.1-1.4, 2.1): `fleet_desk_autostart` has three modes and `bounded` is the default — only a request made now starts a desk, the takeover watch starts and replaces none, at most `fleet_desk_autostart_max_per_hour` (3) desk starts an hour. Tests: with the cap check and the takeover gate disabled 6 fail; the five fleet files 240 passed. The owner's machine runs `bounded` (it ran `off` from 09:15 until then). Still open inside the change: the measurement after a working day (2.2) and the role rule's text (3.1). The takeover's asker wake and interrupt paths keep no switch; they type into sessions that already run.
- **reported:** 2026-12-07 by the owner, after an agent he told to notify the other projects woke about fifty agents and he reset every session („fölkeltett … 50 agentet, megevett 30%-ot … a heti keretemből, és ki kellett resetelni mindent"), with the instruction that nothing unneeded is started again („most se indítod újra … azt ami nem kell"). The fifty and the 30 % are his numbers and were not measured here.
- **measured:** `journalctl --user -u set-web` and `-u set-agent-owner`, 2026-12-07. Both services restarted at 09:09:35. Between 09:11:06 and 09:13:49 the owner started 14 desks, each on a `fleet takeover: <id> -> start (unclaimed for N s; project P had no live desk)` line with N between 45 955 and 60 455 (12.8 to 16.8 hours). A first wave of ten such starts ran 09:00:24 to 09:07:33 with N up to 64 122 (17.8 hours), before the reset. One project got a desk in both waves, for two different requests. The requests were open in the engagement ledger since the evening before (eight of the nine still open at 09:13 were 12.7 to 15 hours old, five of them one sender's same notice to five projects).
- **cause, read in the code:** `TakeoverWatch._claim` starts a desk for every unclaimed open request older than the stall bound, and the only upper bound is the engagement waiting bound. A desk closes after its quiet window, so the next round finds the project's next request with "no live desk" again and starts another: one desk per request, not per project. A reset that closes every desk makes every waiting request startable in the same round. `set-fleet-ask <project>` as a REQUEST has the same shape at the sending end: one notice to N projects is N desk starts.
- **fail direction:** act, silently and at the owner's cost: sessions start that nobody at the machine asked for, to serve requests whose sender is long gone, and a reset meant to stop them triggers them.
- **what the brake was tested with:** `tests/unit/test_fleet_desk.py`, `test_fleet_takeover.py`, `test_fleet_room_adoption.py` — 13 tests select on `autostart`; with the three gates switched off 7 of them fail, restored all pass; the five fleet desk, takeover and engagement files together: 222 passed on the heavy-run host. Live: the first takeover round after the 09:15:00 restart (09:16:18) assigned one request to a live desk and started nothing; no `started` line in the owner's log since.
- **the owner's rule, stated the same morning:** one agent per project, started by hand, which may use subagents; nothing starts or wakes a session automatically („projekteknként 1 agent és max csinal subagentet", „én indiítok kézzel ha akarok még1 agentet de autoamtikusan nem kellene").
- **also done on the owner's machine, 2026-12-07 09:19 to 09:30:** the 15 desks of the last wave stopped through the agent owner; all 8 waiting requests withdrawn (open, held and resolving read 0 afterwards); `fleet_parked_wake off`; `watchdog.remediation off`; `set-threads-find.timer` disabled (its Sonnet readers would have run at 02:00 on a weekly limit the quota sampler read at 88 % at 08:50).
- **measured the same morning, 24 hours of session records:** 441 main sessions, 399 M price-weighted tokens (input + 1.25 × cache write + 0.1 × cache read + 5 × output), 65 % of it cache read, 53 % from calls made above 200 k context; 138 of the sessions were fleet-started with a mandate (161.5 M), 215 were headless (61.5 M); 179 subagent transcripts add 166 M.
- **still without a switch (read-only audit, 2026-12-07):** the takeover's asker wake, re-wake after a clear, interrupt and release of a hold (`lib/set_orch/fleet/takeover.py`, loop in `lib/set_orch/api/fleet_mandate.py`). With no desk alive they have no target; they act again as soon as a desk exists. Left on, not measured as a cost: `auto_answer.enabled` (forks the asking session), `permission_verdict.enabled` (a headless call per permission prompt), the bus's per-message triage call.
- **the brake overshoots, reported by the owner 2026-12-07 about an hour after it went in** („lehet tullotunk a celon"): an agent he had started himself needed ONE fresh request delivered to ONE other project, `set-fleet-ask` refused it with `autostart-off`, and the agent stopped to ask him how to proceed. The refusal worked as written; the cost moved from tokens to the owner's attention. The switch cannot tell that case (one fresh, addressed request from a hand-started agent) from the three that burned the limit (a notice fanned out to many projects, a desk per stale request after a reset, a replacement per stalled desk). What would separate them, to be decided in the change: a request-age bound for any start, no start from the takeover's claim or replace paths, one desk per project, and a machine-wide cap on desk starts per hour.
- **fixed when:** an OpenSpec change decides and specifies it (it changes the `fleet-engagement-takeover`, `fleet-room-request-adoption` and `fleet-ask-batch` contracts): a request older than a stated bound is never a reason to start a desk; a round starts at most a stated number of desks; a notice that asks for nothing cannot be sent as a REQUEST to many projects at once; and whether the default becomes `off`. A test for each, and after a restart of both services with old requests open the owner's log shows no start.

### B-351 — `glm_read.deny` binds the GLM reader and the finder only: a GLM coding session in an allowed tree can run a machine-wide tool whose output names denied projects
- **state:** partial (2026-12-26) — closed for `set-progress`, `set-threads` (`list`, `status`, `--candidates`, `--asks`, `--about`, `find --dry-run`, `eval`), `set-kb` linked search, and MCP fleet/KB tools (`fleet_overview`, `fleet_project`, `fleet_waiting`, `kb_search`/`kb_get` `_kb_project`). `providers.resolver` exports `SET_PROVIDER=<chosen>` into every launched agent; `glm_read.is_glm_session()` returns True for any explicit non-`anthropic` `SET_PROVIDER` (`glm`, `agy`, `gemini`, custom aliases) and falls through to GLM model aliases / non-Anthropic `ANTHROPIC_BASE_URL` when unset or `anthropic`; `glm_read.denied_registry_sets()` + `is_denied()` decide denial per resolved path across all registered names and directory basename so aliased or basename-denied projects are hidden in listings, cross-references (`about_project`, `about_projects`, `links`, `--about`), status alias hints, and waiting-queue / DM-room items. Held by `test_b351_glm_session_hides_denied_projects_in_registry_wide_tools` (`tests/unit/test_glm_read.py`). **Live activation:** `set-agent-owner` must be restarted (`set-fleet-owner-restart`) before newly started agents inherit `SET_PROVIDER`, already-running `agy` sessions have no `SET_PROVIDER` until restarted, and MCP server inheritance of `SET_PROVIDER` should be checked once on a live GLM/`agy` session. **Still open:** `set-doctor`, `set-watchdog`, legacy MCP orchestration tools reading `get_projects()` (`list_worktrees`, `get_ralph_status`, `get_activity`, `get_worktree_tasks`, `get_team_status`), and external `set-agent-comm` bus history.
- **reported:** 2026-12-07 by the owner, who asked whether GLM had taken anything out that counts as a leak („nezd at hogy a GLM nem vitt-e ki semmitt ami kiszivargas"); found by this session's audit of the answer.
- **measured:** a script over the session store of this repository, last 40 hours: 40 sessions whose model is GLM, 2709 tool calls, 2753 tool results. File tools (Read, Edit, Write, Grep, Glob) with a target outside this repository: 0. Terms of the machine's private deny list in any tool result: 0 of 51 (the matcher was checked on a known positive: 50 of 50 plain terms match their own file). Names of other registered projects in a tool result: 2, both in ONE result — a GLM session implementing the progress feed ran `bin/set-progress preview --days 2`, which reads the git history of every registered project, and the output it got back carried one tag line each of two projects that the default deny pattern matches (project name, tag name, committer name; no change text, no file content).
- **fail direction:** pass, silently. The deny list says "nothing of these projects goes to the second provider"; it is consulted by `set-glm-read` and by `set-threads find`, and by nothing that a GLM agent holding Bash can run. A brief that forbids such a command is an instruction, not a constraint. The same holds for every tool that reads across the registry: `set-threads list`, `set-progress preview`, `set-kb search`, the bus history.
- **what it was NOT:** no client name, no deny-list term, no file of another project, and nothing published — the range of 158 commits since 2026-12-05 scans clean (`set-leakscan --range`, exit 0).
- **fixed when:** a session that runs on GLM cannot get a denied project's data out of a registry-wide tool: either those tools drop projects matching `glm_read.deny` when the calling session's provider is GLM (the provider is visible in the environment the launcher sets), or the GLM launcher's permission rules refuse them. A test: the tool run with the GLM environment and a registry holding a denied project prints nothing of it.

### B-350 — a `glm_read.deny` list stored as JSON text denied nothing, so the GLM reader ran in projects the list names
- **state:** closed 2026-12-07 in the commit that adds this entry — `glm_read._list` parses the text of a JSON list, and a deny value that opens like a list and does not parse now DENIES everywhere (`denied_by` returns a reason) instead of allowing everywhere. Three tests in `tests/unit/test_glm_read.py`; with the JSON branch switched off two of them fail, with the unreadable branch returning `None` the third fails (restore checked with `cmp`), 339 pass with the fix. On the machine it was found on: `denied_by("<a name the pattern matches>")` answered `None` before and the pattern after.
- **reported:** 2026-12-07 by this session (thread-ledger). Found by a real `set-threads find --dry-run` of code not yet committed: all 574 planned session reads were assigned to GLM, among them every project of the family the default deny pattern exists for. Not found by three review rounds or 300 unit tests: every test passed the deny list as a Python list or left it unset.
- **measured:** `set-config get glm_read.deny` printed a JSON list; the machine's config file holds it as a STRING (the text of that list), because `set-config set` stores what is typed. `local_config.get("glm_read.deny")` returned that string, `_list` split it on commas into ONE entry — the whole bracketed text — and `fnmatch` matched no project name against it. The sibling setting `glm_review.projects` already parsed JSON text before calling `_list`; the deny list did not. The key was written after the 2026-12-05 config backup (three backups, none holds it) and the reader shipped 2026-12-06 01:15 (`ee2859dc`), so the list was dead for its whole life on that machine, about a day.
- **was it used, measured:** yes. In the session store of one project the pattern matches there are three headless GLM sessions of 2026-12-06 13:43–13:45 whose first prompt is the reader's own ("You are a READER for another agent"). So `set-glm-read` ran three times in a tree its deny list names, and was not refused. What those three runs read was not inspected here. Four more headless GLM sessions of the last four days sit in denied projects' stores without the reader prompt (other GLM use, outside this setting; not classified).
- **fail direction:** pass, silently, and it is the one direction this setting exists to prevent: a project's content went to a second provider while the configuration said it could not. Writing the list down in the documented way is exactly what switched it off; an unset key kept working, because the built-in default is a Python tuple.
- **fixed when:** `denied_by` returns the pattern for a matching name when the setting is the text of a JSON list (test), an unreadable list denies (test), and on the affected machine `set-glm-read` in a matching project exits 3.
- **left open by this entry, for the owner:** whether the three reader runs matter for that project's data rules; and the same class in other list settings — the `threads.skip` / `threads.find.skip` readers had it too and are fixed with the finder's commit; `heavy_runs.hosts` is stored the same way and was not checked.


### B-347 — an agent the owner reaped after a clean self-exit is recorded with `cause-unmeasured`, and its end with work open tells nobody
- **state:** closed in code (2026-12-26; live persistence active after next `set-agent-owner` restart; browser check of `fleetCloses.ts` wording pending per `ui-quality.md`). Second half (`mandate` thread source) already shipped in archived `2026-12-06-thread-ledger-collect` task 2.8. First half: `lib/set_orch/fleet/owner.py:AgentOwner._reap()` now persists the observed `waitpid` status via `close_record.record_reaped_exit()` (locked atomic JSON under `fleet-reaped-exits.json`, moving corrupt files aside without losing read errors), `lib/set_orch/fleet/close_record.py:measure_cause()` surfaces it as `owner-reaped` when the transient scope has unloaded, `openspec/specs/fleet-close-record/spec.md` specifies `owner-reaped`, and `web/src/lib/fleetCloses.ts:reasonText()` formats the description. Measured: `test_fleet_close_record.py`, `test_fleet_owner.py`, and `web/tests/unit/fleetCloses.test.ts` passed on the heavy-run host.
- **reported:** 2026-12-06 by the owner, about a consumer project's agent: „bezarta a sessiont de semmi sem folytatta", and to the restarted agent: „ez magatol meghalt".
- **measured:** the same evening, read-only. The agent owner's journal: `fleet owner: reaped <label> (pid …, exited cleanly)` at 21:07:13, one second after the transcript's last records (a `queue-operation` enqueue and a `system` record at 21:07:12), and three minutes after the session wrote a handoff (auto-clear log: `arm` at 21:04:11, then two `skip … not typing this pass`). The mandate's `ended.closing` for the same end: `reason: ended`, `cause: {unmeasured: cause-unmeasured}`, `open_work: {change: …, unticked: 1, ticked: 15}`, `focus: handoff … written`. `close_record.measure_cause` reads the cause from the systemd scope (`LoadState == loaded` and not active); a transient scope is unloaded the moment its process exits, so the branch cannot be taken for a self-exit, and the exit status the owner just logged is not passed in. WHY the process exited is not measured: no OOM line in the kernel log for that window, exit status clean.
- **fail direction:** an absence that reads as "nothing known". The fleet saw a clean exit with one task unticked and a handoff armed, and recorded the cause as unmeasured; nothing restarted the agent and nothing told the owner, who found it by looking. The successor never loaded the handoff by itself.
- **fixed when:** the closing record of an agent the owner reaped carries what the owner observed (exited cleanly / exit code / signal), with a test on the builder; and an end that is not `agent-done` with nothing continuing the session appears as an open thread within the hour (`thread-ledger-collect`).

### B-349 — two fleet start tests read the machine's own lean-start setting, so they fail on a machine that has one
- **state:** fixed 2026-12-06 (this commit) — the tests' `_daemon` helper pins `lean_start.plan` to "nothing configured". On this machine, which has a lean-start list: `.venv/bin/pytest tests/unit/test_fleet_mandate_delivery.py -q` → 33 passed (2 failed before the pin, the same two). The start and recover paths WITH a list stay covered by `tests/unit/test_fleet_lean_start.py`, which drives `_do_start` / `_do_recover` itself.
- **reported:** 2026-12-06 by the session that built `mandate-done-open-work`, while rerunning the mandate test files.
- **measured:** `.venv/bin/pytest tests/unit/test_fleet_mandate_delivery.py -q` → 2 failed: `test_a_start_without_a_mandate_is_exactly_what_it_was` (`assert call["argv"] == list(ownerd_mod.DEFAULT_AGENT_ARGV)`: "Left contains 2 more items, first extra item: '--settings'") and `test_a_recovery_without_a_mandate_is_untouched` (`resume_argv` is a list that ends in `--settings {...}`, expected None). Both fail the same way in a clean worktree of `HEAD` without that change. Cause, by reading: `ownerd` calls `lean_start.plan` (`lib/set_orch/fleet/ownerd.py:680`, `:822`), which reads the plugin and MCP-server lists through `local_config.get`; the tests' `_daemon` helper does not stub it, so the argv they assert carries whatever this machine has configured.
- **fail direction:** closed (a false red), and only on a machine with a lean-start list — a clean CI runner passes. The cost is that the two tests cannot tell a real regression of the no-mandate start from the machine's setting.
- **fixed when:** the helper pins the lean-start plan (or the config directory) so the argv does not depend on the machine, and both tests pass with a lean-start list configured AND fail when a start without a mandate gains an argument.

### B-348 — `set-fleet-mandate done` ends the mandate and stops the calling session at once, with no look at work still open or running, and nothing continues it
- **state:** fixed 2026-12-06 by `c73ebe7c` (change `mandate-done-open-work`; the owner chose "refuse, plus `--partial`") — the done step measures first and refuses with exit 3 while a task of the declared change is unticked, another command of the session is running, or a measurement failed; `done --partial "<what is left>"` tells the requester and ends nothing; a close with unticked tasks is flagged `open-work`. Evidence: `tests/unit/test_fleet_work_agent_done.py` + `tests/unit/test_fleet_close_record.py` 162 passed, 17 mutations each fail a test; on the live endpoint after the service restart, all 32 records with unticked tasks carry the flag (31 of them `agent-done`). Not yet seen: a real work agent being refused, and a real `--partial` (task 3.4 of the change, which stays open for it). Not part of the fix, by the owner's choice: starting a successor for an order left open.
- **reported:** 2026-12-06 by the owner, with a screenshot of a fleet work agent he had to reopen by hand: *„ezt én nyitottam ujra mert bezarta de utana semmi nem folytatat … nem nyilt uj session a workerek meg gondolom mentek a lecsóba"*.
- **measured:** `lib/set_orch/fleet/mandate_cli.py` `_done`: it posts the `[done]` line to the requester, calls `store.end(mandate_id, "agent-done", …)`, then `_stop_label(label)` — three steps with no check between them for unticked tasks of the mandate's change, a handoff with open steps, or background tasks and subagents of the calling session. In the reported case (read-only survey of the session's transcript, the mandate store and the close records): the agent called `done` at a MILESTONE of its order; its tool result reads "interrupted: the session ended before this call's result was recorded"; the transcript then has no event for 2 h 11 min, until the owner resumed the session by hand; the requester's room holds the `[done]` line and nothing after it; no successor was started by anything. When the resumed session ended again, its close record said `open_work: 1 unticked`. Size, from `GET /api/fleet/closes` on the same evening (records exist since 2026-12-04): 195 closes with reason `agent-done`; open work was measured for 32 of them, and 31 of those 32 had unticked tasks at the close; for the other 163 it is `unmeasured`, so nothing can be said. The header's "flagged" count (73 of 343) does not answer this: `close_record.flagged()` flags by close REASON (`ended`, `stopped`, `gone`, an unanswered request), and an `agent-done` close is never flagged, whatever was open.
- **fail direction:** silent, and in the costly direction — the requester reads `[done]`, the board item looks finished, and the open part of the order has no owner. Background workers of the stopped session die with it, unrecorded.
- **not the cause (ruled out by the survey):** the daily idle-close (no record with that reason in the window; its last ledger line is 2026-12-01).
- **fixed when:** (1) `done` on a mandate whose change has unticked tasks, or whose session has running background work, does not stop the session silently: it either refuses with the open items named, or records them and hands them to the requester as an open request — the owner decides which; (2) an `agent-done` close with open work measured is flagged on the header like a cut; (3) a test drives `_done` with an unticked task list and asserts the chosen behaviour, and one asserts the flag. Related: B-205 (an agent that stays open after its task) is the opposite direction of the same decision.

### B-346 — an answer delivered by session, without the call it was meant for, can land on the session's NEXT prompt
- **state:** closed in code (2026-12-26; live browser check of the Now card `callId`/text-clear pending per `ui-quality.md`). `question_relay.deliver_answer()` now accepts `call_id` and refuses when the session's waiting record has moved to another call; all three callers (`relay_teach.teach`, `auto_answer_worker.send_proposal`, and `api/now.post_act` requiring `callId` + `web/src/lib/nowCard.ts` / `web/src/pages/Now.tsx` passing `callId` and clearing typed text on `callId` change) now pass `call_id`. Updated `openspec/specs/agent-question-relay/spec.md`. Measured: `test_b346_deliver_answer_refuses_mismatched_call_id_across_all_three_callers`, `test_fleet_now_api.py`, and `tsc -b --noEmit` passed on `itldev1`.
- **reported:** 2026-12-06 by a sonnet review of the relay-permission-remember change (round 3); the race is older than that change.
- **measured:** by reading, not run. `deliver_answer(session_id, text)` reads the session's CURRENT waiting record and writes to its id. Three callers pass no call id: `rt.teach` (`lib/set_orch/fleet/relay_teach.py`), the automatic writer (`lib/set_orch/fleet/auto_answer_worker.py`, which has the call id in scope) and `lib/set_orch/api/now.py`. The dashboard's answer route passes the call id since relay-permission-remember and is refused with 409 instead.
- **fail direction:** an answer written for question A answers question B, which nobody judged. No rule can travel this way: only the route writes one, and it names the call.
- **fixed when:** `deliver_answer` takes the call id, the three callers pass it, and a test replaces the waiting record between a caller's read and the write and asserts nothing is written for the new call

### B-345 — a failed re-read of a relay row's detail takes the row's controls away for up to five seconds
- **state:** closed in code (2026-12-26; live browser check pending per `ui-quality.md`). `web/src/components/FleetRelayBoard.tsx` now stores `details: Record<string, RelayDetail>` and `detailErrors: Record<string, string>` separately (with per-id sequence tracking), keeping the last good `RelayDetail` and its controls/focused inputs mounted across transient re-read failures while showing `Re-read failed (showing last read): <err>` on the row and clearing it on the next good read. Measured: `web/tests/unit/fleetRelayBoardMulti.test.tsx` (`B-345`) and `tsc -b --noEmit` passed on `itldev1`.
- **reported:** 2026-12-06 by a sonnet review of the relay-permission-remember panel change; the defect is older than that change.
- **measured:** by reading, not run. `web/src/components/FleetRelayBoard.tsx`: the 5 s read stores the error text in `details[id]` when a detail read fails, so the row's detail is not an object, and everything drawn from it — Allow, Deny, the options, a rule being typed — is unmounted until the next good read. Typed text survives in state; the focus does not.
- **fail direction:** a control disappears under the pointer; nothing wrong is sent.
- **fixed when:** a component test makes the second detail read fail and asserts the row's buttons and the focused input are still there, with the failure said on the row

### B-344 — the relay board keeps ONE "sending" id for all rows, so a click on a second row re-enables the first row's buttons while its answer is in flight
- **state:** closed in code (2026-12-26; live browser check pending per `ui-quality.md`). `web/src/components/FleetRelayBoard.tsx` now tracks in-flight sends per row (`sending: Record<string, boolean>` plus `sendingRef` re-entrancy guard), so clicking a second row neither re-enables the first row mid-flight nor lets one row's completion clear another row's lock. Measured: `web/tests/unit/fleetRelayBoardMulti.test.tsx` (`B-344`) and `tsc -b --noEmit` passed on `itldev1`.
- **reported:** 2026-12-06 by the same review; older than that change, widened by its second control on a permission row.
- **measured:** by reading, not run. `web/src/components/FleetRelayBoard.tsx`: `sending` is a single string. Row A in flight sets it to A; a click on row B sets it to B, which enables A's buttons again; A's `finally` then sets it to null and enables B's mid-flight. A second answer to A (Allow after Allow + remember, or Deny after Allow) can then be sent; which one the server acts on was not measured.
- **fail direction:** a second answer where one was meant; with the new control, an Allow that follows an Allow + remember may arrive without the rule or with it, by order of arrival.
- **fixed when:** the in-flight state is a set of ids, and a component test holds row A's request open, clicks row B, and asserts row A's buttons stay disabled

### B-343 — a host list set through the environment is reported `config-unreadable` when the machine config file is damaged, although the list itself was read
- **state:** closed (2026-12-26). `RemoteUsageHistory.scan_round()` in `lib/set_orch/usage/remote.py` skips the `machine_file_state() == "unreadable"` early exit when `SETCORE_USAGE_HISTORY_HOSTS` is set in the environment, while `configured_hosts()` still raises `ConfigUnreadable` if a string host reference falls back to an unreadable `config.json` for `heavy_runs.hosts`. Updated `openspec/specs/usage-history-remote/spec.md`. Measured: `test_b343_env_host_list_scans_even_when_machine_config_file_is_damaged` and `tests/unit/test_usage_remote.py` passed on `itldev1`.
- **reported:** 2026-12-06 by a sonnet review of the usage-history-remote-hosts change (round 6 of the backend).
- **measured:** by reading, not run. `lib/set_orch/usage/remote.py` `scan_round` asks `local_config.machine_file_state()` first and treats `unreadable` as an unreadable host list. `local_config.get` answers from the environment (`SETCORE_USAGE_HISTORY_HOSTS`) before it opens any file, so with that variable set the list is readable while the round still scans nothing.
- **fail direction:** closed — hosts are not scanned and the answer says why, in the wrong word. Nothing is drawn as current that is not.
- **fixed when:** a test sets the environment variable to a valid list, damages `config.json`, runs a round, and the host is scanned with no `sources_error`

### B-342 — a usage host whose registration raises in a round keeps its state, counts and alias digest in the collector until the server stops
- **state:** closed (2026-12-26). `RemoteUsageHistory` in `lib/set_orch/usage/remote.py` now uses `_drop_host_locked()` both for departed hosts and in the registration exception handler of `scan_round()`, clearing `_state`, `_scanned_at`, `_last_error`, `_buckets`, `_models`, `_counts`, and `_ssh`. Measured: `test_b342_host_whose_registration_raises_is_evicted_from_all_maps` and `tests/unit/test_usage_remote.py` passed on `itldev1`.
- **reported:** 2026-12-06 by the same review.
- **measured:** by reading, not run. `RemoteUsageHistory.scan_round` guards each host's registration on its own; a host that raises is left out of the new order, and the cleanup of departed hosts works from the names of the list, where it still stands. Its entries in `_state`, `_buckets` and `_ssh` stay. It is not listed as a source meanwhile, and a later good registration brings its old counts back until its next scan.
- **fail direction:** a leak, and for one round old counts shown with the state they had; the alias digest still catches a changed alias.
- **fixed when:** a test makes one host's registration raise in a round and asserts that host has no entry in the three maps after it

### B-341 — an ended question's forum post never leaves Discord: forum mode only renames, archives and locks it, about four minutes after the answer
- **state:** fixed 2026-12-06 (change `relay-discord-forum-delete`, this commit) — an ended forum post is deleted: 36 deletes on the real forum between 18:32 and 20:12, each 20 to 62 s after its call's ended record, no refusal (`set-relay-discord status`: "0 waiting for removal", "no refusals")
- **reported:** 2026-12-06 by the owner, with a screenshot of the forum channel showing five permission posts one to two minutes old that he had already answered on the machine: „discordos üzeneteket is kelene frissiteni mert ezekert közben megvalaszolhatom itt is a gelep és discordon nem tűnnek el. igazaból discordon el is kelene tunjon a kartya ne maradjon ott a veégtelenségig”.
- **measured:** read-only, the same evening. `lib/set_orch/fleet/relay_discord.py`: an ended forum post goes through `_archive_post` → `Discord.close_post`, one `PATCH` of the thread with a new name, `archived: true`, `locked: true`; there is no thread delete anywhere in forum mode (the archived change `2026-12-01-relay-discord-forum-board`, decision D4, chose archive on purpose). Discord's forum list keeps showing archived posts. The bridge's log for one post: posted 18:14:30, "closed, no longer waits" 18:16:30, "post archived (locked)" 18:18:34 — four minutes: the 120 s grace after posting (`GRACE_S`), then the 120 s linger (`DEFAULT_LINGER_S`), each rounded up by the 60 s poll timer. `set-relay-discord status` at that moment: 4 open posts, 3 waiting for archiving, none with a waiting record, no refusal recorded. Not measured: what the forum list showed for each of the five posts, and whether the bot may delete a thread (it locks them, which needs the same permission).
- **fail direction:** nothing is lost; a question that is over keeps asking for attention. The capability guide's "ended cards leave after 2 min" is true of board mode only.
- **fixed when:** an ended forum post is deleted (a `DELETE` of the thread) after its linger, with a test on the route called; a post answered on the machine is gone from the forum list within the linger plus one poll; the guide's row says what forum mode does.

### B-340 — the usage scan counted no GLM request at all: it keyed a request on `requestId`, which a GLM record does not carry
- **state:** fixed 2026-12-06 (this commit) — `docs/research/scripts/usage_scan.py` keys on `requestId`, or on `message.id` where a provider sends none. Rerun over 24 h: 18 251 requests where the old key gave 18 097; GLM 144 requests, 2.3 M weighted, 0.4 % of the day.
- **reported:** 2026-12-06 by a peer session of this project (the usage-history chart thread), over the bus; it measured 1327 GLM requests in 7 days that the scan never saw.
- **measured:** over the transcripts touched in 24 h, counting assistant records with a `usage` block: Claude 18 097 with `requestId`, GLM 144 with `message.id` only, synthetic 10 with `message.id` only. The script's `if not u or not rid: continue` dropped every one of the 154.
- **fail direction:** a zero that looks like a measurement — every "GLM carried x % of the volume" figure taken from this scan was a floor, and a GLM desk's cost was invisible in the per-project and per-class tables. The size of the miss is small here (0.4 % weighted), but the scan could not have shown it growing.
- **fixed when:** a transcript holding a GLM assistant record yields a row for it; the 24 h rerun reports a non-zero GLM count.

### B-339 — when the process table cannot be read, the direct heavy-run count is 0: the gate reads a blind machine as an idle one
- **state:** closed (`c881ad18`) — decided 2026-12-06 by the owner through the question relay: an unreadable process table counts as saturated ("Telítettnek számít"). `direct_runs()` returns `None` for unreadable; `decide`, `saturated` and `--status` treat it as no local room; the wait is bounded by `max_wait_s`, then the run starts locally and the ledger says so. Tests: `test_an_unreadable_process_table_is_unknown_not_zero` and the blind-table tests of `tests/unit/test_heavy_runs.py` (142 passed); change `heavy-runs-blind-is-saturated`, verified on sonnet (0 findings above suggestion) and archived, so the rule is in `openspec/specs/heavy-run-offload/spec.md`.
- **reported:** 2026-12-06 by a sonnet review of the B-333 follow-up.
- **measured:** `lib/set_orch/heavy_runs.py`, `direct_runs`: `return 0` when the snapshot is `None`, and its `except` returns 0 too; the docstring states it ("the behaviour before this count existed"). The spec promises fail-toward-busy per tree (an unreadable member counts the tree), not for the table as a whole.
- **fail direction:** open — a failed `ps` lets the gate admit direct heavy runs on a machine that may already be saturated. `--status` now says the table was unreadable instead of printing a bare 0 (same follow-up), so the blind state is at least visible.
- **fixed when:** the owner's choice is recorded in the spec's requirement for the direct-run count, and a test with a failing `ps` holds whichever value was chosen.

### B-338 — `set-fleet-ask` cannot reach a project whose room with the asker has no member yet: `--batch` and a direct request are both refused
- **state:** closed (2026-12-26). `ask_cli._send_with_room_fallback()` is now shared by `ask()`, `batch()`, and `tell()`: on `ROOM_REQUIRED` or `SEAT_NOT_IN_ROOM` it opens the room of two via `sac dm <target>`, retries inside it, and if a newly-opened `dm-` pair room still has `(nobody yet)` and refuses `--to`, retries in that two-party `dm-` room without `--to` (in addition to `set-agent-comm` `55e4430` adding pair projects to `participants()`). Held by `test_b338_batch_and_direct_ask_succeed_when_dm_room_has_nobody_yet` (`tests/unit/test_fleet_ask_cli.py`).
- **reported:** 2026-12-06 by this session, sending one request to eight projects.
- **measured:** six sends went out; two `--batch` sends answered `not sent — the bus refused the request to <project>: sac: send: nobody in "dm-<project>--set-core" is called '<project>' — the room has: (nobody yet)`. A direct request to one of the two then found a live seat and was refused the same way, naming that seat (`<project>#<id>`), also after `sac dm <project>` had answered `"created": false` with the note "every session of both projects is in it, today's and tomorrow's — no join needed".
- **fail direction:** loud for the sender (exit text says "not sent"), but with no way forward: the first contact with a project is exactly the case where the room is empty, so a request that can wait cannot be parked and a live seat cannot be addressed. The `sac dm` note states a membership the send does not see.
- **fixed when:** in a registry with a project that never shared a room with the asker, `set-fleet-ask <project> "<text>" --batch` returns a held engagement id, and a direct request to its live seat is delivered; a test holds both.

### B-337 — `test_exactly_one_module_writes_and_it_is_the_migration_one` is red at HEAD: the provider package has had a second writer since the id-table refresh landed
- **state:** closed (2026-12-26). Renamed to `test_only_migration_and_upstream_refresh_write` in `tests/unit/test_providers_config.py`, expanded the write token set with `write_bytes(`, `os.replace(`, `.rename(`, and updated the exact permitted writer set to `{"migrate.py", "upstream.py"}`. Measured: `tests/unit/test_providers_config.py` passed on `itldev1`.
- **reported:** 2026-12-06 by this session, running the provider tests for an unrelated one-line change.
- **measured:** `set-run-heavy -- .venv/bin/python -m pytest tests/unit/test_providers_config.py -k exactly_one_module` → `AssertionError: expected only migrate.py to write; found ['migrate.py', 'upstream.py']`. `lib/set_orch/providers/upstream.py` came with `91555c7d` (B-191) and writes the machine's provider file by design.
- **fail direction:** an always-red guard — the test exists so that no further module starts writing a file that holds a credential, and while it is red a third writer would change nothing in its result (same class as B-150).
- **fixed when:** the test names its allowed writers as `{migrate.py, upstream.py}` (or the refresh writes through the migration module), passes at HEAD, and fails again when a write is added to a third module of the package.

### B-336 — `set-project init --dry-run` leaves the hook deploy out of its plan, so a run that adds hook commands reads as "nothing to add"
- **state:** closed (2026-12-26). `bin/set-deploy-hooks` now supports `--dry-run` for general hook deploys (computing the exact `_merge_hooks_jq` plan in memory via `--slurpfile` and listing every hook that would be added, changed, or removed — comparing full hook objects with counts — or `up to date`, treating 0-byte files like missing, without creating `.claude/`, backing up, or modifying `.claude/settings.json`); `lib/project/deploy.sh:_deploy_hooks()` passes `--dry-run` when `DRY_RUN=true`, and `bin/set-project` invokes `_deploy_hooks` in its dry-run branch and avoids `((_deploy_warnings++))` aborting under `set -e` on invalid JSON. Measured: `test_deploy_hooks_*.py` (40 passed) on `itldev1`.
- **reported:** 2026-12-06 by this session, seen twice the same day: the dry-run in two consumer trees listed no hook change, and the real run then added 3 hook commands to each tree's `.claude/settings.json` (diff-checked after the run; nothing was removed).
- **measured:** `bin/set-project:214-232` — the `DRY_RUN` branch reports commands, skills, retired files, the knowledge base and the memory-reference cleanup, then `return 0`; `_deploy_hooks` is called only after it (`bin/set-project:241`). `bin/set-deploy-hooks:89` refuses the flag for the general deploy: "--dry-run is only implemented for --auto-clear". So the plan cannot show a hook change at all.
- **fail direction:** reassuring — the file the plan is silent about is the consumer's hook config, which the deploy rule says to diff-check because gate chains hang off it. The rule's "read the plan — it is honest about its own blast radius" does not hold for hooks.
- **fixed when:** in a tree that lacks a framework hook command, `set-project init --dry-run` names each command it would add to `.claude/settings.json` and the file's checksum is unchanged after the dry-run; in a tree that has them all, it says the hook config is up to date. A test holds both.

### B-335 — `set-project init` dies with exit 141 and no output in a repository with many worktrees
- **state:** fixed 2026-12-06 (this commit) — `get_git_root` in `bin/set-common.sh` reads the whole worktree list before taking its first line. Test `test_many_worktrees_do_not_kill_the_caller` gives exit 141 and empty output against HEAD's function (run through the test's own script) and passes now; live, the dry-run that printed nothing prints its plan.
- **reported:** 2026-12-06 by this session, running `set-project init --dry-run` in a consumer tree at the owner's request.
- **measured:** no output, `rc=141`; `bash -x` ends inside `get_git_root`: `git worktree list --porcelain | grep '^worktree ' | head -1 | cut …` under `set -o pipefail`. `head -1` closes the pipe, `git` takes SIGPIPE once the list no longer fits the pipe buffer; the tree had 59 worktrees.
- **fail direction:** silent — a deploy (and every other tool that sources the file) does nothing and says nothing, in exactly the trees that use worktrees most.
- **fixed when:** the test above; the dry-run prints a plan in a tree with 59 worktrees.

### B-334 — heavy runs of one opted-in project fail on the run host twice as often as locally, 11 of them with exit 127
- **state:** open — the project's desk answered 2026-12-06 with a lead, not a host measurement: (1) the host checkout has no installed dependencies (the install needs access to a private package), so `tsc` and the project's own check command exist nowhere on its PATH — exit 127; (2) work in an uncommitted worktree outside the main tree does not exist on the host when the command `cd`s into it from the main tree (exit 1, "No such file or directory"). So for this project a host run can be trusted only for committed work of the main tree, once dependencies are installed there; `--local --because` is its legitimate valve until then. To confirm on the host: the project's typecheck in its synced checkout.
- **reported:** 2026-12-06 by this session's procedure review (a Sonnet subagent over the heavy-run ledger, 24 h).
- **measured:** ledger, 24 h, one project: 67 of 148 host runs ended non-zero (45 %), 11 with exit 127, against 22 % of its local runs. The ledger holds exit codes only, so a red run that was meant to be red is counted too; exit 127 is not that — a command was missing on the host.
- **fail direction:** an agent sees a run fail on the host for a reason that is not in its code, and passes `--local` next time — the likely carrier of B-332's local runs. With B-332 fixed the agent must state that reason, which will show how often this is it.
- **fixed when:** the missing command is named and the project's run image or prepare step carries it; the project's host exit-127 count over a day is zero.

### B-333 — idle test-runner trees count as direct heavy runs and hold both local slots
- **state:** fixed 2026-12-06 (`808d0059`; `cd460f9d` closed the "names what it counted" clause: `set-run-heavy --status` lists each recognised tree as counted or skipped, from one process snapshot, and the rule has its spec delta) — a recognised tree whose root is at least 300 s old and whose root plus live descendants used under 1 % CPU of that age is not counted; a younger tree, an unreadable member or any error counts it. Age comes from `CLOCK_BOOTTIME`, not the wall clock. 115 tests pass. Written first by GLM-5.3 (the owner's workhorse rule of the same day), with 106 green tests — and the mandatory Sonnet review found it judged the tree by its ROOT alone, so a long busy run behind a thin launcher (`npm test`) would have read as idle and freed its slot on a saturated machine: the opposite defect, fail-open. A Sonnet subagent fixed that; `test_an_idle_wrapper_root_with_a_busy_child_is_counted`, `test_one_unreadable_descendant_counts_the_tree` and the corrected mix test fail on the GLM version. Not shown live: no recognised tree was running at the check (`direct_runs() = 0`).
- **reported:** 2026-12-06 14:12 by a peer session over the bus (a FACT, read 15:45).
- **measured (by the reporter, not re-measured here):** four test-runner process trees at 0.0–0.3 % CPU, 6–26 minutes old, in lane worktrees, counted as direct heavy runs and filled both local slots while load per core was 0.09 — a `--local` run waited with no end. The direct-run count (B-318) reads the process table for command lines the gate recognises; it does not look at whether the tree is doing anything.
- **fail direction:** false busy — the machine reports no room while idle. Since B-332's fix a run no longer goes local by default, so the cost moves to runs that state a reason to stay.
- **fixed when:** a recognised tree that has used under ~1 % CPU for five minutes is not counted (test with a fake process table carrying CPU time and age), and `set-run-heavy --status` names what it counted.

### B-332 — under `heavy_runs.prefer remote`, `--local` and a full host both send the run back to this machine
- **state:** fixed 2026-12-06 (this commit; OpenSpec change `heavy-runs-remote-first`) — under prefer remote, for an opted-in tree with a qualifying host, `--local` without `--because "<reason>"` exits 2 and with one is ledgered; a host that is full, reachable and within its load limit makes the run wait for it, at most `heavy_runs.max_wait_s` (600 s), then this machine. 101 tests pass; the full-host, unreachable-full, overloaded-full, bounded-wait and refusal tests were seen failing (two of them hanging) on the old code. An independent Sonnet review found the unbounded wait, the unprobed full host and the refusal with no qualifying host; all three are in the fix.
- **reported:** 2026-12-06 ~15:25 by the owner, with a process list: this machine at load 19–27 running node test runners and headless browsers while the main run host stood idle („megint ez a gép terhel pedig [the run host] meg üresen áll tesztekre?”, „miért nem kapcsolt be a heavy run stratégia?”, „network gyors, szinkeljen a tavoli gépre és mehetnek a futások tesztek ott ez votl a terv”).
- **measured:** `set-run-heavy --status`: this machine load/core 0.87, the main host 0.01 with 1/8 slots held. The process chain of the node test runners (`ps`, parent by parent) ends in `set-run-heavy --local -- npm run check` under an agent session: `decide()` skips every host when `local_only` is set, with no condition. Ledger, 24 h: the two busiest opted-in projects ran 149 and 132 runs locally against 148 and 81 on a host. A second path gives the same result without the flag: under `prefer remote`, when no host takes the run, `decide()` falls through to a local slot if this machine has room.
- **fail direction:** silent — the run succeeds, nothing says it stayed here, and the owner's desktop carries the load the hosts were registered for.
- **fixed when:** under `prefer remote`, for an opted-in tree that can leave, `--local` without a stated reason is refused and with one is recorded in the ledger; a host that is merely full makes the run wait for it rather than run here; tests hold both, each seen failing on the old code.

### B-331 — the heavy-run ledger drops the `why` it was changed to record
- **state:** fixed 2026-12-06 (this commit) — `why` passes `record()`'s filter. The old test read `decide().why` and never went through `record()`; the new ones read the real `ledger.jsonl`. Live: `set-run-heavy --local --because "ledger proof for the why field" -- true` left `"why": "local only (--local): ledger proof for the why field"` in the ledger's last line.
- **reported:** 2026-12-06 by this session, while measuring B-332.
- **measured:** `6f3643a7` made `run()` pass `"why": d.why` to `record()` for a local run, but `record()` filters every entry through `allowed = {"at", "project", "where", "wait_s", "run_s", "exit"}` (`lib/set_orch/heavy_runs.py`). Counted in the live ledger: **0 of 899 entries** carry `why`, 46 local runs in the last two hours among them.
- **fail direction:** false absence — the question the field was added for ("why did this run stay here?") still has no answer, and the commit reads as if it did.
- **fixed when:** a test writes a local run through `record()` into the real file and reads `why` back; a proof run on this machine shows the field in the ledger's last line.

### B-330 — auto-clear clears a session whose background agent is still running; the owner wants a /compact there, never a /clear
- **state:** fixed in the package and deployed in set-core's own tree on 2026-12-08 (see the dated line below); open until the gate is seen answering `compact` or `wait` for a real session with a running background agent. First requested from set-claude-handoff (owner of `templates/clear-gate.mjs` and `watch-auto-clear.sh`; set-core deploys copies under `.claude/hooks/`) via `set-fleet-ask`, 2026-12-06.
- **reported:** 2026-12-06 by the owner: „handoff auto-clear ha van hater agent akkor viszont clear nem jó csak compact”.
- **measured:** `clear-gate.mjs` gate 4 (`background`) is OFF by default since 2026-11-23 (`DEFAULT_BACKGROUND_WORK_BLOCKS`), and when on it reads only the handoff's prose against `BACKGROUND_NONE_PATTERN` — "the gate never looks at processes — only at that declaration" (its own header, lines 38–45). Every running watcher on this machine is started without `--background-work-blocks` or `--compact-on-background` (`/proc/<pid>/cmdline` of all `watch-auto-clear.sh`, 2026-12-06 ~11:30), so a session with a live background subagent is cleared like any other. The 2026-11-23 rerun showed the agent itself SURVIVES the clear; what is lost is the context that launched it — the result lands in a fresh session that does not know why it asked.
- **measured 2026-12-07 (cost side, so the reason is not misread later):** a week of real sessions, `docs/research/scripts/idle_wake_scan.py` and `context_policy_replay.py` (`docs/research/token-usage-2026-12-06.md`, section "What the two measurements say", point 7). The prompt cache lives one hour on this account, and compacting at a wait saves about 1 % on the wake. So this entry's reason is correctness (the session keeps the work it is waiting for), not the cost of waking a large session; a cost argument must not be used to widen or to drop it.
- **2026-12-08:** re-requested on the owner's word and delivered. The batched copy (`e-f40fb24e504a`, sent 2026-12-07 23:02) found no live desk; the direct request of 12:11 (`e-52b64b876c2d`) started the desk and points at the held entry, asking for one answer. No answer yet when this line was written.
- **2026-12-08, answered and deployed in this tree:** set-claude-handoff `1a79ef8` (its tests 265 of 265, by its desk's report). The gate reads the transcript for a background Agent, fork or Workflow with no completion notification or TaskStop (plain bash and the bus watch excluded) and then never clears: `compact` at the size threshold with a fresh handoff, otherwise `wait`. Here: `.claude/hooks/clear-gate.mjs` and `.claude/hooks/watch-auto-clear.sh` are byte-equal to that commit's templates (`git hash-object` against `git rev-parse 1a79ef8:templates/<file>`; before the copy both equalled older templates, so no local edit was lost) and `set-core-auto-clear.service` was restarted. NOT measured here: a real session with an open background agent meeting the gate. Other trees' copies are their projects' to refresh.
- **fail direction:** silent loss of purpose — the agent's result arrives, nothing errors, and the cleared session either ignores it or redoes the work.
- **fixed when:** the gate MEASURES a running background agent from the transcript (an Agent/fork/Workflow launched in the background with no completion notification yet) and, by default, answers `compact` (or waits) instead of `clear`; a test holds a transcript with one such open agent → action ≠ clear; set-core's deployed copies are refreshed.

### B-329 — after a clear, the new session cannot find a meeting capture the old session started, so the capture runs unattended and its poll is never re-armed
- **state:** OPEN — routed 2026-12-06: the discovery half to the set-copilot desk, the reload half to the set-claude-handoff desk (set-core's own part is the auto-clear re-prompt wording, tracked here until both answer).
- **reported:** 2026-12-06 by the owner in a live meeting, relayed by the Studio session (verbatim: *„kompakt és clear után detachelt neki az eredeti copilotos pid és így elvesztette a fonalat … ezt az autó clearesbe kell majd meg a copilotba”*, *„kell ezt megoldani”*).
- **measured (by the reporter, in its own tree — not re-measured here):** a capture started `--detach` under session A kept recording after the automatic clear; session B (new `CLAUDE_CODE_SESSION_ID`) had no skill context, its poll Monitor (30 min cap) expired ~12:33 and nothing re-armed it; `set-copilot status` read the default dir and said "capture: stopped" while the capture ran; `${CLAUDE_CODE_SESSION_ID}` in the skill pointed at a dir with no capture. Recovered by hand with `SET_COPILOT_DIR` set to the old dir.
- **fail direction:** silent loss of the meeting thread — the capture is alive, the status says stopped, nothing consumes the transcript.
- **fixed when:** after an automatic clear in a tree with a live capture, the new session is told which runtime dir holds it and re-arms the poll, and `set-copilot status` run without `SET_COPILOT_DIR` finds the live capture by its pid file (a test with two runtime dirs, one live).

### B-328 — a replayed request in the session log reopens a finished tool call, so a finished agent reads `working` and idle-close never closes it
- **state:** fixed 2026-12-06 (this commit) — `fleet/state.py` gains `_replayed(entry)`: an entry whose `type` is set and is not `assistant`/`user` is a copy, not a turn. `_outstanding_calls`, `who_has_the_floor`, `_last_text` and `_last_handover` skip it. Tests `test_a_replayed_request_does_not_reopen_a_finished_call`, `…_does_not_take_the_floor`, `…_is_not_the_excerpt` — all 3 failed with `_replayed` forced to `False` (`-B`, no cache), 121 passed with the fix across the state/handover/waiting/work-agent-done suites. Live: on the two agents still showing it, `_outstanding_calls` went 2 → 0 and 1 → 0, `read_state` = quiet, floor = person.
- **reported:** 2026-12-06 ~09:30 by the owner: the fleet is full of finished sessions (screenshot: 21 tiles, nine `*-desk` tiles marked working with a cost warning).
- **measured:** `/api/fleet/agents` showed every finished desk as `state: working, tool: Bash, runtime_status: idle, declaration_ignored: idle`, its excerpt saying ALL DONE. A full scan of the logs found no unanswered `tool_use`; the fleet's own `_outstanding_calls(_tail(log))` found 2 and 1, each with `timestamp: None`. The carrier: `api-request-blob` entries (53 in one log; no `timestamp`, no `isSidechain`, `message.role = "assistant"` with the request's `tool_use` blocks), written after the call's `tool_result`. The 256 KB tail held only 159 lines and started between the result and the blob. `set-fleet-idle-close --dry-run --hours 6` listed such agents under "kept, busy right now".
- **fail direction:** fail-open toward the owner's screen and the sweep — a finished agent reads as busy, so it is never closed and the fleet fills up; the floor read `agent`, so it was not offered as waiting either.
- **fixed when:** after a set-web restart, `/api/fleet/agents` shows no agent `working` whose log holds no unanswered `tool_use` (tests above).

### B-327 — the relay listed set-core as "not wired" because it matched hook commands by exact bare name, while set-core calls them by path
- **state:** fixed 2026-12-06 (this commit) — `question_relay._runs` compares the program's file name (quotes stripped, path dropped), used by every check in `_hooks_in`. Test `test_a_hook_called_by_its_path_counts_as_wired` fails with HEAD's `question_relay.py` (`-B`, no cache); `test_a_path_to_another_program_does_not_count` guards against over-matching. 59 passed across the relay wiring suites. Live: `unwired_projects()` = `[]` (was set-core with all six hooks missing).
- **reported:** 2026-12-06 ~00:45 by the owner: the fleet header said set-core was not wired to the relay, while the question it asked was on the board.
- **measured:** `unwired_projects()` returned `{'project': 'set-core', 'missing': [all six hooks]}`; `.claude/settings.json` wires each as `"$CLAUDE_PROJECT_DIR/bin/set-hook-…"` since 694589bf (B-322, 2026-12-05 17:46), and `_hooks_in` compared `h.get("command") == RELAY_HOOK`.
- **fail direction:** false absence — and the wiring path (`wire`) adds every "missing" hook to `settings.local.json`, so wiring set-core from that list would have doubled every relayed question.
- **fixed when:** the header shows no unwired project for set-core after a set-web restart (test above).

### B-326 — the fleet takeover retries a desk start that is refused for a permanent reason every minute, forever, and logs neither the reason nor a refusal the asker sees
- **state:** fixed 2026-12-06 (this commit) — `TakeoverWatch.run` catches `DeskRefused`: a reason in `PERMANENT_REFUSALS` ends the engagement `failed` with that reason (`EngagementStore.mark_refused`, open → failed), logged as a WARNING with reason and detail; `unmeasured` stays open and is retried, also logged with its reason. The `-> start` line is now written after the start succeeded. Tests `test_a_permanently_refused_start_fails_the_request_with_its_reason_b326`, `test_an_unmeasured_refusal_stays_open_for_the_next_round_b326`, `test_a_refused_start_is_not_logged_as_a_start_b326` — 3 failed with HEAD's takeover.py in place (`-B`, no cache), 158 passed with the fix across the takeover/adoption/engagement suites. NOT done: the asker is not told on the bus; the failed state shows only in `set-fleet-ask --list/--show`.
- **reported:** 2026-12-05 23:20 by the owner (asked whether the takeover starts a desk every minute); measured by the set-core seat.
- **measured:** `journalctl --user -u set-web.service --since -2h -o cat | grep -c "fleet takeover:.*-> start"` = 550; the same 2 h carry `the round raised DeskRefused` 111 times for each of 5 open engagements, unclaimed for 1–6.5 days. `fleet desk: started a desk` appears only 3 times in those 2 h, for other requests — so NO desk is started by the loop: the cost is a wasted round, ~6 600 log lines a day, and requests that never end. Causes behind the refusals: one project has no entry in `~/.config/set-core/projects.json` (`jq '.projects["<name>"]'` = null → `unknown-project`, `lib/set_orch/fleet/desk.py:272`), the other has a root but is not on the bus. `lib/set_orch/fleet/takeover.py:617` logs only `type(exc).__name__`, so the journal never says which; and `:679` logs `-> start` BEFORE the attempt, so every refused round reads as a start.
- **fail direction:** silent toward the asker — the request stays `open`, nobody is told it can never be served, and the log line claims a start that did not happen.
- **fixed when:** a `DeskRefused` with a permanent reason (`unknown-project`, `archived`, `not-on-bus`, `not-trusted`, `start-location`) ends or parks the engagement with that reason and tells the asker once; the warning carries `exc.reason`; the next hour of the journal holds no repeated `-> start` for those ids. `unmeasured` stays retryable.

### B-325 — the fleet's answer-wake records `gone` for a live asker whose session was cleared since it enrolled on the bus
- **state:** fixed 2026-12-05 (this commit) — `lib/set_orch/fleet/takeover.py` `_asker_row` gets a third fallback, `seat_owner_pid`: the bus registry's `agents[<agent>].seats[<seat>].owner` is the claude process that holds the seat, and the inventory row carries that `pid`. A row of a different project with the same pid is refused (pid reuse). Tests `test_a_cleared_asker_is_found_by_the_pid_that_holds_its_seat_b325` (fails without the fix: 1 failed with HEAD's takeover.py, file copy, `-B`, no cache) and `test_a_reused_pid_in_another_project_is_not_the_asker_b325`. Live check: the incident's asker seat now resolves to its fleet terminal (pid and label match). Needs a set-web restart to reach the running loop.
- **reported:** 2026-12-05 22:11 by a consumer seat over the bus (an idle-wait reload parked ~2 h on a fleet request answered 36 min before its clear); traced by the set-core desk.
- **measured:** the engagement ledger recorded the answer at 20:09:31 and `asker wake: gone` at 20:09:51 for an asker that wrote a handoff 36 min later. Its bus seat `<proj>#6d17fae2` still names the session id it enrolled with; the same process's inventory row has session `bcf727be…` after a `/clear`, and its `seat` field is a different value. `_asker_row` matched by seat name, then by session-id prefix: both miss. set-web's journal for 2026-12-05: `asker wake: gone` 11, `moved` 1, `not-fleet-held` 1 — so the wake was dead for nearly every asker that had been auto-cleared once.
- **fail direction:** silent. `gone` is final, so the asker is never woken, and nothing shows that a live session was declared gone.
- **fixed when:** the wake finds a cleared asker by the pid that holds its seat (test above), and the next day's journal shows `gone` only for sessions that really ended.

### B-324 — a heavy run offloaded from a git worktree found no git repository on the host
- **state:** fixed 2026-12-05 (this commit): `heavy_runs.sync` makes a worktree's copy a plain checkout — the tree without its `.git` pointer, the common git dir (without `worktrees/`), then the worktree's own HEAD and index; a pointer FILE an older sync left is removed first. Test `test_a_worktree_is_synced_as_a_plain_checkout_b324` fails with the worktree detection mutated away (1 failed), and its control `test_a_main_checkout_still_syncs_its_git_directory_whole_b324` passes either way; the file: 82 passed. Live: a detached set-core worktree offloaded to the first host ran `git rev-parse --short HEAD` → the worktree's HEAD, `git status --short | wc -l` → 0, on the host.
- **reported:** 2026-12-05 ~19:10 by a consumer desk over the bus, measured twice: its project check and an apply-cycle group gate (one paid group run wasted) failed on the host with `fatal: not a git repository`. Workaround used there: `SETCORE_HEAVY_RUNS_PREFER=local`.
- **measured:** verified on the host before entering: the synced copy of a worktree holds the worktree's `.git` FILE, `gitdir: <controller checkout>/.git/worktrees/<name>`, a path that does not exist on the host. `heavy_runs.sync` rsyncs the tree with its `.git` as-is; for a main checkout `.git` is a directory and travels whole, for a worktree only the pointer travels.
- **fail direction:** closed (the run fails loudly), but every gate that calls git fails on the host, so a worktree's heavy runs cannot leave the machine.
- **fixed when:** a run offloaded from a worktree runs `git rev-parse HEAD` and `git status` on the host and gets the worktree's HEAD and a clean status for a clean tree. A test that fails without the fix, and that live check.

### B-323 — with the auto-answer off for an agent, a relayed question shows on the board with no text and no answer buttons
- **state:** closed 2026-12-05 — fixed in 602e86f7 (+ dist 9d4cd4a5): the off path keeps the questions in a record with outcome `off` and no verdict. Python tests: 2 new, both fail with the call removed; 107 relay tests and 27 board tests pass. Looked at live by the owner on the next relayed question from an agent that is off (19:1x): the board showed the text and the buttons.
- **reported:** 2026-12-05 by the owner, with a screenshot of the relay board: one row, "auto off for this agent", "The decider has no record of this call (2 question(s)), so its text is only on the channel or in the terminal" (*„megint allnak döntések sorban auto relay amit nem latok de megis varakozik"*).
- **measured:** the row was `relay-6e754a4f-d359df9a`, handed over 18:27:02 (`relay.log`), released to the terminal from the fleet at 18:31:35 and answered there. `auto_answer_worker.outbound` takes the switch-off path for an agent that is off (`aa.agent_off`) and forwards the envelope unchanged, so no `auto-answer/<call>.json` is written; the board's detail reads the question text and options ONLY from that record. The waiting record (`question_relay._relay` → `waiting/<sid>.json`) holds the count, not the text. The same holds when the auto-answer is off as a whole.
- **fail direction:** false absence: a question that waits on the owner is on the board without the question, so it cannot be read or answered there, only at a terminal.
- **fixed when:** a call forwarded on the off path (agent off, or the auto-answer off) has a record with its questions and options and no verdict, the board shows the text and the option buttons, and the decider column says it did not look because it is off. A test that fails without the fix, and a look at the board in the browser.

### B-322 — five commands added on 2026-12-05 were never linked into `~/.local/bin`, so two hooks this repo's own `.claude/settings.json` calls by bare name exited 127 in every set-core session
- **state:** fixed for set-core's own tree 2026-12-05 (this commit). The machine was fixed at 17:28 by linking the five (`ln -s <checkout>/bin/<name> ~/.local/bin/<name>`, as `install_scripts` does); transcripts show the last hook exit 127 at 17:28:02 and none after. The structural hole is now closed for set-core: every `set-hook-*` in its `.claude/settings.json` is wired as `"$CLAUDE_PROJECT_DIR/bin/<name>"`, so a new hook runs from the checkout the moment it is committed. `set-deploy-hooks` treats that form as the same hook as the bare name. Before this it matched by exact string, which is how a bare `set-hook-heavy-run` twin got appended beside the project-bin one (127 before the link, run twice after). Tests: `tests/unit/test_deploy_hooks_project_bin.py` (2, both failed on the old script); all 22 deploy-hooks tests pass. **Still open for consumers:** they have no `bin/` and keep bare names, so a new hook reaches them only after `./install.sh`; that window is what `set-doctor`'s `install/commands` check and the watchdog catch, as they did here.
- **renumbered:** recorded locally as B-320 at 17:28; a different B-320 (the heavy-run gate) reached the shared register first at 17:29, so this one is B-322.
- **reported:** 2026-12-05 by set-watchdog (finding `877dcf55a8c2a5b7`, doctor-delta `install/commands` fail).
- **measured:** `set-doctor --json` at 17:27 → `install/commands fail: 5 of 68 installer command(s) missing from ~/.local/bin: set-run-heavy, set-hook-heavy-run, set-recall, set-hook-recall-correction, set-hook-handback`. All five first appear in `07cd49b7` (12:29) and `853d1b63` (13:48). `command -v set-hook-handback` / `set-hook-recall-correction` → nothing; running one by bare name → `command not found`, exit 127. `.claude/settings.json` calls both by bare name (`set-hook-recall-correction` in UserPromptSubmit, `set-hook-handback` in Stop), so neither ran in a set-core session between those commits and the link; Claude Code treats 127 as a non-blocking error, so nothing showed. `set-hook-heavy-run` was covered by its `$CLAUDE_PROJECT_DIR/bin/` twin. After the link the same check returns `warn` (the 4 pip console scripts of B-229), not `fail`.
- **fail direction:** open: the hooks silently did not run.
- **fix direction (not decided):** wire set-core's own hooks as `"$CLAUDE_PROJECT_DIR/bin/<name>"` as `set-hook-heavy-run` already is, or have the commit/doctor flow link new `bin/` entries — a choice for the change that next touches hook wiring.
- **fixed when:** a commit adding a bare-named hook command cannot leave that hook exiting 127 on this machine; today's instance: `set-doctor` `install/commands` is not `fail`, and the next doctor-delta tick passes `877dcf55a8c2a5b7`.

### B-319 — a worktree kept outside its checkout ran as its own unregistered project, so heavy runs from it never offloaded
- **state:** fixed 2026-12-05 (this commit): `heavy_runs.project_name` falls back to the main checkout (the parent of git's common dir) when the tree's own path is not registered; `tree_name` gives every other tree of a project its own synced copy on a host (`<project>--<dir>`). Tests: `test_a_worktree_outside_the_checkout_runs_as_its_project`, `test_each_tree_of_a_project_gets_its_own_synced_copy`, `test_an_unregistered_tree_keeps_its_directory_name`.
- **reported:** 2026-12-05 by set-core's own session, while the owner reported this machine at load 48–60 with box2 idle.
- **measured:** the heavy-run ledger recorded `"project": "wt-record-access"`, `where: local`, for a consumer's worktree under a cache directory. That consumer is opted in, but the runner looked its opt-in up under the worktree's directory name and found none.
- **fail direction:** closed for the machine: every run from such a worktree stayed local, whatever the load.
- **fixed when:** a run from such a worktree resolves to the registered project. Held by the tests above.

### B-321 — a project's worktree copies on a host were never prepared, and two trees of one name shared one synced copy
- **state:** fixed 2026-12-05 (this commit). (1) The prepare mark is per synced copy (`.set-heavy-prepared/<copy>`), not per project. (2) Every tree other than a project's registered checkout syncs to `<project>--<dir>-<hash6 of its path>` (an unregistered one to `<dir>-<hash6>`). (3) A separate clone whose `origin` matches a registered checkout's runs as that project (scp and https forms compared as host/owner/repo). Tests `test_each_synced_copy_of_a_project_is_prepared_on_its_own`, `test_two_unregistered_trees_with_one_name_never_share_a_synced_copy`, `test_a_clone_of_a_registered_project_runs_as_that_project` fail on the old code (3 failed) and pass; `tests/unit/test_heavy_runs.py`: 70 passed.
- **reported:** 2026-12-05 by set-core's own session, from the heavy-run ledger after B-319's fix.
- **measured:** on the first host, `~/set-offload/aiplus-…--board-layout`, `--wt-integrate`, `--wt-merge` had no `node_modules` while the main copy had; the only prepare mark was the project's. B-319 gave worktrees their own copy but left `prepare()` keying its mark by project, so the main copy's mark matched. The same consumer's runs on that host exited 127 several times between 17:03 and 17:07. Separately, `find` showed two review clones named `repo` and two named `studio-editor` in different cache directories; both pairs mapped to one synced copy each. A consumer's clone in a cache directory ran as `board-layout-clone`, locally.
- **fail direction:** false red, and silent. A worktree's run on a host failed for want of its dependencies, and that failure came back as the command's own exit code, not as a transport failure. An agent reads it as its code failing. Two same-named trees running at once overwrite each other's copy (`rsync --delete`).
- **fixed when:** the three tests above hold, and a worktree's first run on a host prints "preparing".
- **live, 2026-12-05 17:43:** a scratch worktree of set-core, `set-run-heavy -- .venv/bin/python -m pytest tests/unit/test_heavy_runs.py` → "preparing set-core on itldev1", 70 passed, ledger project set-core / where itldev1 / exit 0; its copy `set-core--wt-b321-<hash>` and mark removed afterwards.

### B-320 — the heavy-run gate refused any command that merely NAMED a test runner, and its advice would have committed in a host's copy of the tree
- **state:** fixed 2026-12-05 (this commit): `heavy_runs.executed_text` tokenizes the command (quotes respected, a newline separates like `;`) and drops every simple command whose head only reads, prints or installs its arguments (`INERT_HEADS`: git, grep, echo, pip, `command -v`, ssh, …); the patterns run over what is left. Commands that RUN their arguments (find, xargs, env, timeout, uv, bash -c, `git bisect`) stay judged; an unbalanced quote is judged whole as before. Tests `test_a_runner_named_as_an_argument_of_an_inert_command_is_not_a_run` and `test_a_run_behind_a_wrapper_a_shell_or_a_separator_is_still_a_run` both fail on the old gate (2 failed) and pass with the fix; `tests/unit/test_heavy_runs.py`: 67 passed.
- **reported:** 2026-12-05 by set-core's own session, after `heavy_runs.prefer remote` made the gate active on an idle machine.
- **measured:** a probe of `gate()` under prefer remote refused `git commit -m "fix the pytest flake"`, `grep -rn pytest tests/`, `pip install pytest`, `command -v pytest`, `echo run npm test later`; the session's own `for c in … pytest …; do command -v $c` and a `python -c` probe naming runners were refused live. The patterns were `(^|\s)pytest\b`-style substring tests over the whole command text.
- **fail direction:** BOTH. Closed: harmless commands refused fleet-wide while prefer remote is on, and the refusal's advice `set-run-heavy -- git commit …` would run the commit in an opted-in project's HOST copy and exit 0 — a commit silently missing here. Open: `bash -c "npm test"` was ALLOWED (the quote before `npm` defeated the whitespace anchor).
- **fixed when:** the two tests above hold both directions.

### B-318 — the heavy-run gate reads a lagging load average, so direct heavy runs started within a minute of each other all see room and pile up
- **state:** fixed 2026-12-05 by change `heavy-runs-count-direct-runs` (option (a)): heavy runs going on the machine without the runner are counted from the live process table, one per tree, and take local slots in the runner's and the gate's room check. Live: two direct `node --test` runs started 2 s earlier at load/core 0.11 → the gate refused a third (exit 2), `set-run-heavy --status` showed `2 direct heavy run(s)`; the unit tests fail with the count mutated away (3 failed). Before the fix: the consumer-side holes measured the same day are asked of their owners: the apply-cycle runs its gates as subprocesses that no hook sees, and one consumer has no run image, so it qualifies for no docker host.
- **reported:** 2026-12-05 by the owner: this machine at load 48, then 60, while box2 was idle.
- **measured:** 15:24, load 52.9 on 32 cores. An agent's direct `timeout 3600 node --test` was admitted by `set-hook-heavy-run`, which allows below saturation (design D7 of `offload-heavy-runs`). Saturation is `load1 / cores > 0.75`, and load1 is a one-minute average: several 31-way `node --test` runs started within that minute all saw room. Minutes later the two measures disagreed by a factor of five: `/proc/loadavg` 29.12, `procs_running` 6.
- **fail direction:** open for the machine: the gate admits exactly the burst it exists to stop.
- **decided 2026-12-05 by the owner (relay answer):** option (a), an instantaneous measure beside load1, so a short targeted test still starts without a slot. Option (b), every direct heavy command through the runner, was rejected.
- **fix direction:** an instantaneous measure beside load1 (the runnable count from `/proc/stat`, or the count of running heavy-pattern processes) would see the burst. Routing EVERY direct heavy command through the runner would be blunter: a one-second targeted test would wait behind full suites for a slot. That trade-off is the decision to make. Either way it changes the spec requirement "The agent gate steers a direct heavy command only while the machine is saturated", so it is a change, not a fix.
- **fixed when:** two direct heavy commands issued within the same minute on an idle machine are not both admitted, without a single targeted test having to wait for a slot.

### B-317 — the permission relay's carrier left its waiting record behind when a signal landed during the verdict pass
- **state:** fixed 2026-12-05 (this commit): `question_relay.permission` opens the `try:` whose `finally:` clears the record as soon as the record exists, so the verdict pass is inside it. Test `test_a_signal_during_the_verdict_pass_still_removes_the_record` failed on the old code (the record existed after the SystemExit) and passes with the fix; `tests/unit/test_permission_relay.py`: 23 passed.
- **reported:** 2026-12-05 by set-core's own session, from a paired full-suite run on a Linux docker host.
- **measured:** `test_a_carrier_killed_mid_wait_removes_its_record[SIGTERM]` and `[SIGHUP]` failed on the docker host and passed here: the carrier exited 0 (the handler ran) but the record stayed. The record is written by `hand_over_one`, then the verdict pass runs (its first import is slow on a cold tree), and only then did the `try:` around the wait open.
- **fail direction:** open: a session closed in that window leaves a record, and the bridge keeps the channel post open for a question nobody waits on.
- **fixed when:** a SystemExit raised during the verdict pass leaves no record. Held by the test above.

### B-316 — the issue manager compares ISO timestamps as strings, so a deadline in another UTC offset expires early or late
- **state:** open. The issue manager belongs to the dormant orchestration engine (`fleet-era-consolidation`), so it is registered and not fixed. Fix it if the engine is revived.
- **reported:** 2026-12-05 by set-core's own session: the only test that failed locally and passed in a docker run.
- **measured:** `lib/set_orch/issues/manager.py:130` checks `now_iso() >= issue.timeout_deadline`. `now_iso()` returns local time (`2026-12-05T15:28:51+01:00`). A deadline written as UTC 300 s ahead (`2026-12-05T14:33:51+00:00`) compares as already passed. `test_issue_state_machine.py::TestTimeoutApproval::test_timeout_not_expired_stays` fails here (CET) in both local baselines and passes in a UTC container.
- **fail direction:** open. Under a positive offset an issue awaiting approval moves to FIXING up to the offset early, without the approval it waited for.
- **fixed when:** the comparison parses both timestamps; the test above passes under `TZ=Europe/Budapest` and `TZ=UTC`.

### B-315 — a `literal:` allow entry was matched only against a line's first 160 characters, so it missed a name deep in a long line and could silence a far-away finding
- **state:** fixed 2026-12-05 (this commit): a line finding carries a `context` window of 160 characters either side of its match, and a `literal:` entry is matched there. Findings without a line (paths, commit and tag messages) keep their old text. Tests `test_a_literal_is_seen_next_to_a_match_deep_in_a_long_line` and `test_on_a_long_line_a_far_away_literal_does_not_silence` both fail on the old scanner (2 failed) and pass with the fix. `tests/unit/test_leakscan.py`: 133 passed. `--tree` on set-core: 175 findings and 77 blocking with both the old and the new scanner.
- **reported:** 2026-12-05 by a consumer desk over the bus. Verified in the code before entering: `_scan_pairs` stored `line.strip()[:160]` as `text`, and the allow filter matched `literal:` entries against `text`.
- **measured:** by the reporter, a generated one-line JSON bundle (142 KB) carrying an allowed company name failed as env-marker although its `literal:` entry was present. Here, the first test reproduces it: a 600-character pad before the name.
- **fail direction:** both. Closed: an allowed value deep in a long line blocked. Open: a literal in the first 160 characters silenced a finding anywhere in the line, up to 4 000 characters away. The second test holds the open half.
- **fixed when:** a literal next to a match deep in a line silences it, and one far from the match does not. Held by the two tests above.

### B-314 — the heavy-run gate refused harmless commands whose heredoc BODY named a test runner
- **state:** fixed 2026-12-05 (this commit): `heavy_runs.without_heredoc_bodies` drops every heredoc body before the gate matches; the command around the body is still matched. Test `test_the_gate_ignores_heredoc_bodies_but_not_the_command_around_them` fails with the stripping mutated away (1 failed) and passes with it; the file: 39 passed.
- **reported:** 2026-12-05 by set-core's own session, twice within minutes, while the machine was saturated.
- **measured:** `cat >> <handoff>.md <<'EOF' … .venv/bin/python -m pytest tests/unit … EOF` and `cat > <spec>.md <<'EOF' … pytest-qt … EOF` were both refused with "This machine is saturated … Run the heavy command through the runner": `gate()` matched `DEFAULT_PATTERNS` against the whole Bash text, heredoc bodies included.
- **fail direction:** closed — harmless writes were blocked, and an agent could route a plain file write through the runner and wait for a slot for nothing.
- **fixed when:** a heredoc that only names a test runner passes under saturation while a heavy command after the body is still refused — held by the test above.

### B-313 — knowledge of the machine's own automation does not reach a session in another project, so agents hand a solved step (a login, a test-account password) back to the owner
- **state:** fix shipped and rolled out 2026-12-05 (change `recall-delivery`, the owner's go-ahead on the relay). `set-project roles` wrote the capability section into 50 registered trees, all git-excluded. The 24 skipped were missing paths and data repositories. `set-deploy-hooks` put both hooks into all 50 git trees, each checked by reading its settings back. The first pass reached only 7 trees: the deploy's "already canonical" early return did not know the new hooks, a fail-quiet defect fixed in the same change and held by `tests/unit/test_deploy_hooks_recall.py`. The after-measurement is still pending. The machine capability map is rendered into every generated role rule. The owner correction hook and the handback guard are in the base hook set. `set-kb` indexes the native memory as `@memory`. `set-recall` handles candidates and the audit (`docs/reference/recall.md`). **Baseline**, `set-recall audit --days 21` on 2026-12-05: 6 066 transcripts, 1 243 interactive sessions, 3 666 owner turns, 11 owner corrections (in 11 sessions), 695 handback turns, knowledge-base search in 22.3% of sessions, a memory read in 33.6%. **Guard precision**, `--replay-guard` against the first five-entry map: with both signals anywhere in the text it would fire 314 times, about 35–40% real in a sample of 24. Restricted to the last 700 characters, request-shaped phrases only, keyword and phrase within 160 characters and not overlapping, and silent when the tool is already named, it would fire 76 times. A sample of 20 judged by hand held 12 real covered handbacks, 3 borderline and 5 false. The once-per-entry-per-session cap lowers the live count further. Closed when the after-measurement two weeks after the rollout shows fewer corrections of this class.
- **first live collect, 2026-12-05:** `set-recall collect` on the live decision log queued 327 hand answers and the doctor reported 321 groups waiting. A recurrence check over the queue (distinct sessions per group) found 0 groups seen in two sessions; the six "×2" groups were each one session's question relayed twice, and 110 of the 327 answers were an option pick or a yes/no. Counting entries made one-off decisions look like lessons. Fixed in `recall-delivery` task 8.1: count is distinct sessions, a one-session relay answer is left out of the list and the doctor line (`--all` lists it). After the fix `set-recall candidates` reports 0 waiting and 321 one-off groups left out.
- **first live fires, 2026-12-05 (rollout ~13:51 to ~20:15):** the runtime state holds two real fires besides the smoke test. (1) 16:15, set-core: the agent handed over a paid server order that also mentioned a root password; the guard named the login tool; the agent said in one line why it did not apply and handed over. That is the designed path, and the reminder was borderline. (2) 18:41, a consumer session: the agent offered "/login, you type the password". The guard fired, but the owner typed at that moment; the Stop hooks were recorded `hook_cancelled`, so the block never arrived, yet it is marked fired (task 8.2). The owner's reply pointed at the box-driving tool, and the correction hook missed it (task 8.3). Corrections queued since the rollout: 0. Method: the handback state file in `$XDG_RUNTIME_DIR`, and the two transcripts read around each fire time.
- **reported:** 2026-12-05 by the owner (dictated: agents tell him to do by hand what the login tool, the test accounts and the test machines already do; *„hát erre építettünk komplett rendszert"*).
- **measured:** a script over the last 21 days of Claude Code transcripts on this machine (6 052 sessions; 1 212 interactive `entrypoint: cli`). (1) Human turns that correct the agent toward an existing automation, after removing compaction summaries, artifact text and agent briefs: about a dozen clear cases between 2026-11-16 and 2026-12-04 across six projects ("why do you need me for a test account", "the login tool should handle it", "is the login tool not installed here? it would solve it"). (2) The login tool's procedure lived in the per-project native memory of the projects that built or used it; that memory is per-repository by design and is not read by any other project. A per-family capability map rule (*"for X use our product Y"*) existed only in one product family's trees; after it landed there, corrections of this kind stopped in those trees and an agent offered the login tool unprompted (2026-12-04). The trees without it (the test-machine tool's own repo, the `set-*` repos, two others) carry no line about it in any loaded rule. (3) `set-kb` indexes only the current repository root (`set-kb sources`: one root, no channels), so neither the native memory directory nor a sibling project's docs are searchable from a session; the MCP `kb_search` tool was called once in 1 212 interactive sessions (the `set-kb` CLI in 270). (4) The auto-answer decider abstained on 881 of 2 127 questions in the same window; the owner then answered 578 of them by hand, and those answers became a taught rule only when the owner pressed *teach* (about a dozen taught entries across all projects).
- **fail direction:** toward the owner: each miss costs his attention and is invisible to every gate, because a hand-back looks like correct caution.
- **fixed when:** a session started in a project that never used the login tool, asked to sign in to a test account, reaches for the login tool without being told; and a correction of this class leaves a reviewable rule candidate behind instead of evaporating with the session. Re-run the transcript count after the fix and compare.

### B-313 — `GET /api/fleet/agents` takes 25-48 s in the running set-web, against 2.5 s for the same function in a fresh process, so the watchdog's 20 s probe times out
- **state:** open — cause not found. Real, not a false alarm: the watchdog read was right.
- **reported:** 2026-12-07 00:06 by set-watchdog (finding `service-health` 9113a64ede7d4915, `TimeoutError`; the wake-storm, auto-clear-miss and permission-park probes failed to read the fleet payload at the same time), checked by the set-core desk.
- **measured:** 2026-12-07 00:07-00:10, set-web pid 2752057 (up 1 h 28 min, 171 threads, 1.5 GB, 166 % CPU in `top`, host load 10). `curl -m 60 127.0.0.1:7400/api/fleet/agents` → 200 in 48.1 s, 45.4 s, then 31.4 s and 24.7 s; `HTTP_TIMEOUT_S` in `fleet_watchdog/probes.py` is 20. Other routes on the same server were fast (`/api/fleet/watchdog` 0.009 s, `/api/fleet/engagements` 1.4 s). `cProfile` of `fleet_agents(False)` in a fresh process: 2.49 s total, of which 1.22 s `_servable_checkouts` (147 calls, 85 k `realpath`, 177 subprocess runs). So the work is about 2.5 s alone and 10-20 times that inside the server: contention (GIL or threads, with the CPU busy) rather than one slow call. No `py-spy` on this machine, so which thread holds the time is not measured.
- **fail direction:** noise plus a blind dashboard. The watchdog opens findings and starts a desk for a server that does answer, and a person's screen polling this route every ~5 s waits half a minute.
- **fixed when:** `GET /api/fleet/agents` answers inside the probe timeout while the server is under its normal load; the next measurement is the per-thread stack of a slow request (`py-spy dump` or a `faulthandler.dump_traceback_later` drop-in), then caching `_servable_checkouts` per project, which is repeated per listing.

### B-312 — the watchdog's refused-retry window (B-291) is 15 s, shorter than one set-web restart, so a tick during a restart reports set-web "does not answer"
- **state:** fixed 2026-12-05 (this commit). `REFUSED_RETRIES` 3 → 12 at `REFUSED_WAIT_S` 5 s in `lib/set_orch/fleet_watchdog/probes.py`, a 60 s window, about 4× the measured startup. New test `test_the_refused_window_outlasts_a_measured_set_web_restart` in `tests/unit/test_fleet_watchdog.py` uses a fake clock: set-web refuses until t = 15.6 s. It fails with the constant mutated back to 3 and passes with 12. B-291's tests (startup window, still-refused, no retry on a timeout) pass unchanged.
- **reported:** 2026-12-05 by set-watchdog (finding `service-health` 9113a64ede7d4915, triaged "real" and dispatched as e-d515272e4d0e), checked by the set-core desk.
- **measured:** journal (`-o short-precise`). B-310's mitigation restarted `set-web.service` at 10:57:23. `set-watchdog.service` (`After=set-web.service`) was held behind that start job and began at 10:57:26.08. uvicorn logged `Started server process` at 10:57:26.81 and `Uvicorn running on …:7400` at **10:57:42.42**: 15.6 s of startup. The probe logged `refused (attempt 1..3)` at 10:57:26.15, :31.15 and :36.15, then `shared input fleet unreadable: URLError` at 10:57:41.15, **1.3 s before set-web listened**. That one failed read reopened four findings, cost a 40.8 s GLM triage and started a desk. B-291's window was sized to the 1 s gap of a user-manager start, not to a restart. The `After=` ordering puts any tick that falls inside a restart at its start, so this happens on every restart that overlaps a tick, and B-310's guard now restarts set-web on its own.
- **fail direction:** noise. A false "service down" opens findings and starts a desk. A server that stays refused for 60 s, or hangs, is still reported.
- **fixed when:** a refused read that turns into an answer within a measured restart time (15.6 s) produces no service-health finding, and a test holds that.

### B-310 — a corrupted set-web process failed every `set-fleet-ask` with a bare 500 for hours, and the journal had already evicted the evidence of when it began
- **state:** mitigated 2026-12-05 10:57 by restarting `set-web.service`. Guard (2) shipped the same day: the watchdog probe `dashboard-errors` (`lib/set_orch/fleet_watchdog/probes.py`, every 5 min) counts unhandled tracebacks through `fleet_resolve_desk` in set-web's journal and, at 2 or more, restarts `set-web.service` itself — at most once per 30 min and 3 times a day, switch `watchdog.restart_set_web` — reporting a `fail` finding with the count and the exception class (never its message). It restarts locally because its usual hand-off, `set-fleet-ask`, is the path that is broken. On the real journal it counted 15 (`ImportError`) for 10:40–10:57 and 0 after the restart. Its first live tick (11:02) showed two defects, fixed the same day: it counted tracebacks of a process already replaced (it now reads only since the unit's `ActiveEnterTimestampMonotonic` — `--timestamp=unix` is refused by this systemd), and a blocking restart outran the 15 s call bound, so the restart that happened was recorded as failed with no cooldown (now `restart --no-block`). 10 unit tests. Guard (1) shipped 2026-12-05 13:5x: the discovery summary (`lib/set_orch/fleet/discovery.py` `_log_summary`) is INFO only when its counts change, DEBUG otherwise; the desk-forecast warning (`lib/set_orch/api/fleet.py` `_forecast_failed`) is one WARNING per exception class per 5 min, repeats at DEBUG and counted into the next WARNING. Tests `test_the_discovery_summary_is_info_only_when_it_changes_b310`, `test_a_repeating_forecast_failure_warns_once_per_window_b310` — each fails with its guard mutated away. Still to measure: the journal's reach-back after a night. The cause and guard (3) (the CLI message) are open.
- **reported:** 2026-12-05 by the owner (screenshot: a session parked after its clear). Traced: three sessions on two projects got `not sent — refused: Internal Server Error` from `set-fleet-ask` between 02:00Z and 02:18Z; two fell back to a plain `sac send`, which opens no engagement, so the takeover never woke the desk they asked.
- **measured:** journal of `set-web.service` (started 02:12 local): `ImportError: from-import-* object has no __dict__ and no __all__` raised at `lib/set_orch/fleet/engagement.py:179` — `" ".join(value.split())` in `_text`, a line that cannot raise ImportError in a sound interpreter — under `fleet_resolve_desk` → `EngagementStore.open` (283 such tracebacks today; 60 in the last hour before the restart). The same process logged `desk close forecast not computed (ImportError)` 107 times in the 7 min before the restart and 0 after. No engagement was opened between 02:49 and the restart. Concurrent with B-309 (machine-wide node segfaults). The user journal (256 MB cap) reached back only to 04:49: 15 319 `fleet discovery: N agent(s)` INFO lines and 5 444 forecast warnings in six hours evicted everything older.
- **fixed when:** (1) the discovery line logs only on a change, and a repeating warning is rate-limited, so the journal holds a night; (2) the watchdog probes `desks/resolve` health (or counts 5xx in set-web's log) and restarts set-web on a run of them; (3) `set-fleet-ask` on a non-JSON 5xx says the dashboard failed and that a plain `sac send` will not be tracked or woken.

### B-311 — after an auto-clear, a session re-arms a wait that was already satisfied before the clear, or one on a background task of the cleared session, and nothing ever wakes it
- **state:** open, set-core half shipped 2026-12-05 (`310a106b` B-325, `6908c581` change `reply-wake-across-clear`): the answer-wake finds a cleared asker, a `moved` reply is pointed out once to the session that replaced the one that saw it, and `set-fleet-ask --show <id>` prints the answer. Still open: the continue prompts are set-claude-handoff's (`templates/watch-auto-clear.sh`, IDLE WAIT / working continue) — verify a wait before re-arming it; and its keep-going hook — refuse `WAITING ON:` for an answered engagement. The request could not be sent: set-claude-handoff is not on the bus. A reference implementation of the keep-going half exists in the family's vendored copy (aiplus-platform devkit 0.28.2, `LOCAL PATCH 4`: a `WAITING ON:` naming `e-<12 hex>` or `pid N` is measured, an over wait sends the turn back once, unmeasured fails open); it reads the new `GET /api/fleet/engagements/{id}`. The background-task half (a task notification goes to the session that started it) is not covered by either.
- **reported:** 2026-12-05 by the owner ("handoff szerint kellett volna folytatnia több(n)ek is").
- **measured:** fresh sessions after clears 2026-12-04 18:00Z..12-05 03:10Z, read from their transcripts: one re-armed a wait for engagement `e-70dc8860ab8e` whose answer was posted at 21:47 local, 49 min before its clear — a new `sac wait` only sees new entries, so it sat 12 h; two parked on "my background check/test", started by the cleared session — a task notification goes to the session that started it, so neither moved for 10 h. All three moved within a minute of a one-line pointer at 10:58.
- **fixed when:** the continue prompt tells the fresh session to check, before re-arming, whether the awaited answer is already in the room history and whether an awaited background task belongs to the cleared session (then re-run or read its output); and `parked_wake` covers a parked desk/interactive fleet seat whose awaited engagement is already answered.
- **second instance, 2026-12-05 22:11** (reported by a consumer seat, not yet fixed): a fleet request answered at 20:09; the session read the answer, wrote a handoff at 20:45 whose wait was still the prose "asked the desk … to start it", was warm-idle cleared, and the reload obeyed `IDLE WAIT RELOADED` literally: checked the inbox-watch pid, answered `WAITING ON: the desk's answer to e-56c1183c9393`, stopped. ~2 h lost until the owner asked. Gaps beyond the first instance: `sac inbox` shows only unread, so an answer read before the clear is invisible after it; the keep-going hook lets `WAITING ON:` through without checking the named engagement; `set-fleet-ask --list` shows `answered` but not where or what. The fleet's own wake missed it too — B-325, and after that fix it would still have recorded `moved` (final), because the session worked on after the answer and only then was cleared. The plan split: set-core — B-325 (done), an engagement wake that survives a clear (`moved` is not final when the asker's session changed after the answer), `set-fleet-ask --show <id>`; set-claude-handoff — verify-before-re-arm in both continue prompts, a structured `WAIT:` line in the handoff, keep-going refusing `WAITING ON:` for an answered engagement.

### B-309 — node 25.6.1 (linuxbrew) segfaults across the machine, at a rising rate, and leaves no core to read
- **state:** open — cause unknown; no stack yet. **Not node-only:** at 2026-12-05 11:05:06 `set-web.service` (miniconda Python 3.11) died with `status=11/SEGV` two minutes after a restart, and the process before it had been raising an ImportError no sound interpreter raises (B-310); a `git` crash is in `/var/crash` from Dec 4 01:22. Three runtimes faulting on one machine points below them — memory or kernel — before any one program; a RAM test is the next measurement. Later on 2026-12-05: set-web segfaulted again at 11:08:56; with `PYTHONFAULTHANDLER=1` set in a drop-in (`~/.config/systemd/user/set-web.service.d/faulthandler.conf`) from 11:09 it ran 30 min without a fault, so no stack yet. apport events today by hour: 00h 25, 01h 30, 02h 5, 03h 1, 04–10h 0, 11h 34 (a burst at 11:31 inside a container); by signal today 14 × SIGSEGV, 27 × SIGABRT, 1 × SIGTRAP (Dec 4: 19 / 6 / 1). The faults cluster in heavy-load hours (test runs, container runs) with 16 GB of swap in use. **First stack, 2026-12-05 13:19:11** (faulthandler, `PYTHONFAULTHANDLER=1`): set-web, restarted at 13:18:24, died `status=11/SEGV` 47 s later with the faulting thread inside CPython's C json scanner — `json/decoder.py:353 raw_decode` ← `json.load` ← `lib/set_orch/fleet/engagement.py:240 _load` ← `:295 live_asked_by` ← `lib/set_orch/api/fleet.py:308 _attach_desk_forecasts` ← `fleet_agents`. A stdlib decode of a small JSON file does not segfault in a sound interpreter, and it is the same module as B-310's impossible ImportError (`engagement.py:179`). 4 s earlier (13:19:07) a linuxbrew node process crashed too (apport); load average was 50 (1 min), swap 22 GB in use. Two runtimes faulting within seconds, in a load spike, in unrelated code: the evidence keeps pointing at memory (RAM, or pressure-related corruption) rather than at any one program; the RAM test stays the next measurement (deferred by the owner). The restart after the crash first failed (`status=1/FAILURE` at 13:19:17), the next attempt (13:19:22) came up. **Second stack, 2026-12-05 14:26:36**, after 67 min of uptime, load 12.9: the faulting thread was in PURE PYTHON — `lib/set_orch/fleet/mandate.py:147 _text` (`isinstance(value, str) and value.strip()`) ← `:188 _normalise` ← `:242 _load` ← `:252 all` ← `api/fleet.py:184 _mandates_for_listing` ← `fleet_agents`, in an anyio worker thread. A str method does not segfault in a sound interpreter, and it is the same helper shape as B-310's impossible ImportError site (`engagement.py:179 _text`). Both stacks are in the `/api/fleet/agents` listing's file reads on worker threads. Two readings remain and the stacks cannot tell them apart: hardware memory (node crashes machine-wide, the first one 4 s before stack 1), or heap corruption by a C extension inside set-web on another thread. The next discriminating measurement: the RAM test (deferred by the owner), or running set-web under `PYTHONMALLOC=debug`/`python -X dev` for a day to see whether a C extension trips the allocator checks first.
- **cause located, 2027-01-01 — one physical CPU core.** The machine crashed at 2026-12-31 23:59:40 (the journal stops at 23:59:36, no shutdown record; `/var/lib/systemd/pstore/179875798/` holds the kernel dump of that second: `CPU: 9 PID: 149572 Comm: git`, a jump to address 0x1 inside the scheduler tick, then `Kernel panic - not syncing: Fatal exception in interrupt`). Counted over `/var/log/kern.log*` (from 2026-11-29): of the 25 segfault lines that name a CPU, 22 name core 16 (21 on CPU 8, 1 on its sibling CPU 9); the other three are on CPU 0, 11 and 14, and two of those are one program failing inside the NVIDIA library. The kernel oops of 2026-12-26 21:06:23 (`mtree_load`, comm `ps`) was on CPU 8 too. Control: CPU 10/11 has the same top clock (5.8 GHz) and one hit, so it is not only where the scheduler puts single-threaded work. The earlier line "the kernel log has no segfault line" is wrong: `kern.log.4.gz` has them for Dec 1-4. Memory was not short: no global OOM, one per-agent bound hit at 22:56. So both kernel faults on record are on this core. Not proven: why the core fails. Heavy parallel load (ten subagents beside a GPU training) was running at the crash and can only raise the odds.
- **mitigation, 2027-01-01:** drop-ins `~/.config/systemd/user/{app,app-setagents}.slice.d/60-suspect-core.conf` with `AllowedCPUs=0-7 10-31`; measured live on every agent, on `set-web` and on a `systemd-run --user` scope. It does not cover root services, the desktop session or the kernel's own threads: only taking CPU 8 and 9 offline does. The owner did that on 2027-01-01 (`/sys/devices/system/cpu/online` reads `0-7,10-31`); it lasts until the next reboot. Since 2027-01-02 15:20 a root unit, `suspect-core-off.service` (`WantedBy=sysinit.target`, writes 0 to both `online` files), is installed, `enabled` and `active`, so the core should go offline at every boot; no boot has happened since, so that is not measured yet: after the next one `cat /sys/devices/system/cpu/online` must read `0-7,10-31`. **Fixed when:** the CPU is replaced or the core is offline across reboots, and a week of `kern.log` has no segfault outside a known program bug.
- **recurrence, 2026-12-30:** `set-agent-owner.service` (up since boot, 2 days) died with `status=11/SEGV` at 00:10:38 and ended all 21 agents it held; `set-web.service` followed at 00:24:04 and again at 00:24:22, during its restart. Both set-web stacks fault in pure Python: `fleet/stage.py:284 infer_change_candidates`, and PyYAML `composer.py:78 compose_node`. `/var/log/apport.log*`, signal 11 per day: Dec 23: 34, Dec 24: 11, Dec 25: 8, Dec 26: 7, Dec 27: 18, Dec 30: 3. The disk was nearly full (2.6 GB free on `/` at 00:11:10), but the journal holds no ENOSPC, so a full disk is not shown to be the cause. **New lead, not proven:** the CPU is an i9-13900KF, a model with a known instability defect that shows as random faults under load; the BIOS is version 2012 of 2022-10-11, older than the fixes for it, and the running microcode is 0x133. Next measurements, both need the owner at the machine: memtest86+ (already in `/boot`), then a BIOS update and a week of the per-day count. Asked on 2026-12-30, the owner deferred both („Később, majd szólok"): do not ask again, wait for his word. All 21 agents were brought back through `POST /api/fleet/roster/<project>/restore`; an owner that dies by itself still triggers no restore (`set-fleet-owner-restart` covers only a restart it runs itself).
- **reported:** 2026-12-05 by a consumer desk over the bus: `sac wait --once` exited with SIGSEGV (139) four times overnight, once 9 min after a restart.
- **measured:** `/var/log/apport.log*`, crashes whose executable is `Cellar/node/25.6.1/bin/node`: Dec 3: 4, Dec 4: 15, Dec 5 to 08:00: 35. By script: `test.mjs` (node --test children) 31, `sac.mjs agents` 12, `fakedate.mjs` 8, `sac.mjs wait` 4, `sac.mjs doctor` 2 — so not a sac defect. Four of them fell in a set-claude-handoff test run at 01:38–01:39, which still passed (the crashed processes were children). The kernel log since Dec 3 has no MCE/EDAC/hardware-error, OOM or segfault line; swap in use 16 GB of 63, 12 GB RAM available. apport drops every one: "executable does not belong to a package, ignoring"; `ulimit -c` is 0. node itself has been at 25.6.1 since 2026-02-22, so the rise is not an upgrade.
- **fixed when:** a stack from one crash names the faulting frame (e.g. `ulimit -c unlimited` + a core_pattern for these processes, or the watch run under gdb), and the cause it points at is removed; then the per-day count in apport.log returns to the pre-Dec-3 level (0–1).

### B-308 — after an auto-clear the continue prompt is tried ONCE: a `presence=unknown` 20 s after the clear holds it for good, so the fresh session loads its handoff and waits until a human comes back
- **state:** fixed upstream 2026-12-05 in set-claude-handoff `e883690` (`continue_ready`: a missing fresh id or an undrawn input row is waited out every 10 s for up to `--continue-wait`, default 120 s; a typed row still holds at once; `unknown` is logged as unknown). Its new test fails on the old watcher and passes with the fix; 129 of its tests passed. Live 2026-12-05 00:44Z: set-core's copy updated (this commit) and the watchers of set-core and of the two trees that run the package template directly restarted. Rolled out 2026-12-05 09:51Z to the other 41 trees with a running watcher: each copy was replaced only where its sha256 matched a version the package shipped (none was a local edit), atomically (a running bash keeps its old inode), and each unit was restarted only with no FIRE/CONTINUE in its log in the previous 3 min. Verified: all 41 copies hash to the template, all 41 units `active`, each log has a fresh `watcher started` line. The replaced file is tracked in each tree, so it shows as modified there until that tree commits it.
- **reported:** 2026-12-05 by the owner (dictated): a session was cleared after its handoff, the new session loaded the handoff, and it sat there waiting.
- **measured:** every tree's `auto-clear.log` from 2026-11-28 to 2026-12-05 01:40Z: 131 `FIRE` clears; 129 `CONTINUE confirmed`, 2 `CONTINUE held` with no later `CONTINUE` for that agent — `2026-12-01T22:19:01Z CONTINUE held  presence=unknown on fleet agent stb1225-update-path — a human is at the keyboard` (its `FIRE` 21 s earlier said "presence ok"), and `2026-12-01T01:04:18Z CONTINUE held  no fresh session id on pid 735924` (that seat worked on afterwards: its `payback` line counts 20 requests). Code: `continue_owner`/`continue_tmux` (`watch-auto-clear.sh:781-805`) are called once from the `FIRE` branch (`:1043`, `:1097`); a held verdict `return 0`s with no marker, so no later pass retries it. Two more defects in the same line: `unknown` is reported as "a human is at the keyboard", and `safe_to_type` treats `unknown` like `typed`.
- **fixed when:** a held continue is retried on later passes for a bounded time (e.g. 15 min) while the fresh session has no user prompt yet and presence becomes safe; a test drives `presence=unknown` once and then `empty`, and asserts `CONTINUE confirmed`; the log line names `unknown` as unknown.

### B-307 — the fleet roster replaces an unparsable file with an EMPTY one, so the one record meant to survive a crash lost every session id after the dashboard segfaulted overnight
- **state:** move-aside fixed 2026-12-04 (this commit); the recovery offer in the fleet is still open. `roster.record` now moves an unparsable roster to `fleet-roster.json.unreadable-<stamp>` (`_move_aside`) before it writes a fresh document, and logs the new path. Test: `test_a_corrupt_file_is_moved_aside_not_overwritten_b307` (`tests/unit/test_fleet_roster.py`) fails with the HEAD `roster.py` and passes with the fix (the four roster files: 59 passed). Recovered by hand the same day, outside the repository: a tolerant read of the three partial temp files (each complete `{"session_id": …}` object) gave 165 session ids last seen between 12:00 and 02:08 that the live roster no longer holds. 164 of them still have a transcript, including the 11 operator-started agents last seen at 02:07. The list is kept machine-local for the owner, not committed. At the owner's request („csak azt állítsd vissza amiből tényleg folytatni kell a munkát”), each of the 16 agents killed at 02:07 that were not already closed was judged from its transcript's last turns. 13 had finished, or were waiting on the owner or another party, and were left down. 3 were stopped mid-work, all blocked on the hung owner. Their roster entries were written back, and they were restored through `POST /api/fleet/roster/<project>/restore` (all 3 `started`). One picked its work up by itself. One reached its prompt and was woken with one line through `owner_type`; a bus instruction only `sits-unread` when the session has no waiter. One is parked on an open question to the owner. The cause of the main file's corruption is still unknown.
- **reported:** 2026-12-04 by aiplus-office's desk over the bus (relaying the owner: the working threads were gone in the morning, with nothing to say where each had stopped). Found while answering that request.
- **measured:** 2026-12-04, journal plus `~/.local/share/set-core/`. `set-web.service` dumped core (SEGV) at 03:06:19 and at 04:16:57. Each time a `.fleet-roster.*` temp file was left behind, cut off mid-write: 73 637 B and 294 552 B, both failing `json.load`. At 05:46:05 the dashboard logged `fleet-roster.json is unreadable (Expecting ',' delimiter: line 11850 column 32 (char 461661)); treating as empty`. `roster.record` (`lib/set_orch/fleet/roster.py`, the `except RosterUnreadable` branch) then wrote a fresh document over it. The live roster afterwards: 3 839 B, 10 entries, every one a currently running agent. The 04:16 partial temp file still holds labelled entries for 15 of the 20 agents that ended at 02:07 (B-306); one label matched 28 times. 13 of those 20 had no mandate, so the roster was the only record of their session ids. **Cause of the main file's corruption: unknown.** `_write_atomically` writes to a temp file, fsyncs it and renames it, so a crash mid-write should leave only a temp file. The fail direction is LOSS: the module's own rule is that an entry is never dropped for being unusable, and this path drops all of them silently, apart from one WARNING.
- **fixed when:** an unparsable roster is moved aside (kept under a dated name and named in the log), never overwritten. A test holds that `record()` on a corrupt file leaves its bytes recoverable. The lost session ids are offered back from the partial files (a tolerant read up to the last complete entry), or the entry records that they could not be.

### B-306 — a hung agent owner could only be restarted with a plain `systemctl restart`, which ended its 20 held agents with no record of what to bring back; and the hang itself left no evidence
- **state:** fixed 2026-12-04 (this commit), except the hang's cause, which is unknown — see below. `set-fleet-owner-restart` (`lib/set_orch/fleet/owner_restart.py`): when the owner does not answer `list_agents`, it reads what the owner process holds from the kernel instead of refusing: the `/dev/ptmx` fds of the owner's MainPID (`tty-index` in fdinfo), matched to the processes in `set-agent-*` scopes whose stdin is that pty's slave. A scope not on an owner pty (headless, started elsewhere) survives the restart, so it is left out and never restored twice. The `systemctl restart` timeout went from 120 s to 180 s, because a hung owner is killed only at systemd's 90 s stop timeout. The owner daemon (`ownerd.py`, `_arm_stall_dump`) re-arms a `faulthandler` timer every 10 s, so all thread stacks go to the journal when the loop stops ticking for 60 s, and `systemctl --user kill -s USR1 set-agent-owner` dumps them on demand (stacks only, no content). The three "owner too old" hints (`owner_client.py`, `api/fleet.py`, `web/src/lib/fleetProviders.ts`) name `set-fleet-owner-restart` instead of the plain restart. Tests: four new ones in `tests/unit/test_fleet_owner_restart.py`. All four fail against the HEAD `owner_restart.py` and pass with the fix (22 passed). The owner/api files: 237 passed, 1 failed (`test_a_rename_carries_the_record_and_the_layout`, which also fails on a clean HEAD worktree). Live, read-only: `agents_from_process(<owner pid>)` returned the same one held agent as `list_agents`, and left out the one non-held scope. The stall dump is live only from the owner's NEXT restart (the running owner holds agents).
- **reported:** 2026-12-04 01:53 by a consumer project's sessions over the bus (two REQUESTs, one FACT): the owner (pid 9907) was `active`, but `ss -xl` showed its socket's accept queue at 101 of 100. `/api/fleet/owner` and `set-fleet-ask` answered `Resource temporarily unavailable`, and the journal was silent after 01:42:06. The main thread was in state R at 100 % CPU, the other two threads in futex_wait.
- **measured:** journal: the last owner line was 01:42:06.645 (`forgot set-agent-q204-nl-review-test.scope`, right after a normal stop and reap). At 02:05:27 something outside the owner ran a plain stop (not `set-fleet-owner-restart`: `--status` reports no restart). SIGTERM went unanswered, the 90 s stop timeout led to SIGKILL at 02:06:57, and 20 `set-agent-*.scope` units ended between 02:06:57 and 02:07:17 (their ptys closed). One scope that was not held survived. Held went from 21 to 1. `plan_main` at HEAD returned 3 on an unreachable owner, so the plain restart was the only path, and no snapshot was taken. Native session records are deleted with their pid (`~/.claude/sessions` held 2 files afterwards), so the lost sessions cannot be rebuilt from there. **Cause of the spin: unknown.** It was a CPU loop that never yielded (no accept, no signal handler, no log line), not a hot reader callback, which would still have served accept. The process was killed with no stack, which is what the stall dump now captures.
- **fixed when:** the restart path works on an owner that does not answer (the tests above), and the next hang leaves a stack in the journal. Then the spin itself gets its own entry, with that stack.

### B-305 — the deployed model-routing rule still routed a bounded fix to GLM-5.3 after the owner took coding off GLM, so every consumer tree carried a rule that contradicts its own
- **state:** fixed 2026-12-03 (this commit). `templates/core/rules/model-routing.md` (deployed as `set-model-routing.md`) and set-core's own `.claude/rules/model-routing.md`: a bounded fix goes to `sonnet` with a `sonnet` review of the diff, GLM keeps bulk mechanical steps whose output a command or Claude checks, and a bullet states that GLM writes no code. No project-type exception: the decision binds every project, not one family. A tree gets the new copy at its next `set-project init` (provenance-guarded: an unchanged copy is updated, a hand-edited one is left alone).
- **reported:** 2026-12-03 by aiplus-platform over the bus (engagement `e-e96dfdda7eef`), relaying a family desk: row 12 contradicts the family rule that code never runs on GLM.
- **measured:** `templates/core/rules/model-routing.md:12` at 4a3ee6ab: `| a bounded fix whose test defines "done" | GLM-5.3 (…) |`. The owner's decision that superseded it is `docs/research/token-usage-2026-11-28.md:343` ("coding goes back to Opus/Sonnet", 5 of 14 GLM-written commits defective, all fail-open), dated 2026-11-29 — the rule was never updated after it.
- **fixed when:** no row of the deployed rule routes code to GLM (`grep -n "fix" templates/core/rules/model-routing.md` shows `sonnet`/`opus` only).

### B-304 — `set-doctor` ran the module doctors only after the sac doctor, so the run took the two slowest in series, and the watchdog's doctor-delta probe gave up at 240 s while the doctor waits up to a module's declared 300 s
- **state:** fixed 2026-12-03 (this commit). `run_all` (`lib/set_doctor/checks.py`) loads the declarations and the registry first and submits `run_modules` before the machine checks and the sac doctor; the record order is unchanged. `probe_doctor_delta`'s budget is `doctor_budget()` (`lib/set_orch/fleet_watchdog/probes.py`): the longest declared module `timeout_s` + 60 s, at least 240 s and at most 480 s (the unit's `TimeoutStartSec` is 600). On this machine: 360 s. Tests: `test_a_module_doctor_starts_before_the_sac_doctor_finishes_b304` (`tests/unit/test_doctor_modules.py`, start/end timestamps, not wall time) and `test_doctor_budget_outlasts_the_longest_module_declaration_b304` (`tests/unit/test_fleet_watchdog.py`) both fail with the two HEAD sources and pass with the fix; the four doctor/watchdog files: 145 passed. Live: `set-doctor --json` 189.5 s after the fix (was 214.6 s and 256.2 s), against a 360 s budget.
- **reported:** 2026-12-03 by set-watchdog (finding `cc7cc0b812536ff2`, `doctor-delta could not read set-doctor --json`, reason `TimeoutExpired`).
- **measured:** 2026-12-03, load average 13–22: `set-doctor --json` 214.6 s, then 256.2 s with every `checks.run` call timed: `aiplus-doctor --doctor1` 172.6 s, starting at +83.1 s, right after `sac doctor --json` (79.8 s, from +2.9 s). Every other call took ≤ 2 s. `~/.config/set-core/doctors.d/aiplus.json` declares `timeout_s: 300`, above the probe's `DOCTOR_TIMEOUT_S = 240`. Not fixed here, and handed to its owner: `sac doctor --json` alone took 100.7 s and 118.6 s at load average 45, past set-doctor's 90 s adapter timeout, so the first run after the fix carried `bus/sac fail: timed out after 90 s` (and 44 `bus` records skipped). That is the sac doctor's own duration, not the concurrency: it overruns with nothing beside it.
- **follow-up 2026-12-03:** set-agent-comm took the sac doctor's share (its 26ce0e3: `store.agents()` once per report instead of once per project; 75 s → 23.7 s at load ~5, 88 s → 53 s at load ~26) and recommended 150 s for load ~45. `SAC_DOCTOR_TIMEOUT_S = 150` replaces the adapter's 90 s, and `doctor_budget()` counts it with the module declarations (here still 360 s). Same tests, same 145 passed.
- **fixed when:** a module doctor starts before the sac doctor ends, and the probe's budget is above the longest module declaration (the two tests above); a doctor-delta tick reads `set-doctor --json` without `TimeoutExpired`.

### B-303 — the relation map counts an `open` engagement as "waiting" for days after neither its asker nor any desk is among the live agents, so the header's "waiting" number reports people waiting who are gone
- **state:** fixed 2026-12-03 (this commit). `fleet_map` (`api/fleet_mandate.py`, `_asker_gone`) marks an `open` engagement `orphaned` when its asker is a session seat (`<project>#<id>`) that is not among the live agents, and only when the inventory was read; such a relation has `waiting: false` and is counted in the new `counts.orphaned`, not in `counts.waiting`. A bare asker seat (a timer service) is never judged gone. The map draws it grey, labelled `orphaned · <age>`, without the ⚠. No age bound was needed: `waiting` already requires the waiting bound to have passed. Tests: `test_an_open_request_whose_asker_is_gone_is_orphaned_not_waiting` and `test_an_unread_inventory_does_not_orphan_a_waiting_request` (`tests/unit/test_fleet_api_engagements.py`) fail with the HEAD `fleet_mandate.py` and pass with the fix (file: 46 passed); web `fleetMap.test.ts` holds the orphaned marker (51 passed with the panel suite). Live after `set-web` restart: counts went from waiting 3 to `{'waiting': 0, 'orphaned': 3}`; looked at in the browser — header `17 no mandate 1 failed`, the three edges grey `orphaned · 104h` / `44h`.
- **reported:** 2026-12-03 by the user, from a screenshot of the map: "ez még aktuális? elhaltak is benne vannak?"
- **measured:** 2026-12-03, `curl -s localhost:7400/api/fleet/map`: payload age 0 s, agent nodes come from the live inventory (`fleet_agents(include_oneshot=False)`, 10 s cache, `api/fleet_mandate.py` `_listing_for_map`), so the boxes are current. The three engagements counted as `waiting` are 6237, 2663 and 2642 minutes old (4.3 d, 44 h, 44 h); all three have `from_pid` and `to_pid` null — the asker seat is not among the map's live agents and no desk holds them. `failed` edges leave after `FAILED_VISIBLE_SECONDS` (3600 s); `open` ones have no such bound (`fleet_map`, the `shown` filter keeps every `open`/`resolving`/`unmeasured`/`held`).
- **fixed when:** an `open` engagement whose asker is not live (and past an age bound to be decided) is no longer counted in `counts.waiting` and is drawn as orphaned — or is closed by the sweep — with a test on `fleet_map` that holds a dead-asker `open` engagement out of the waiting count.

### B-302 — `set-fleet-mandate done` accepts a done line that claims a message was sent when the agent sent none, then stops the agent, so the claimed result is lost with its session
- **state:** partial (2026-12-26) — done-guard closed; the separate design decision on holding "begin now" until a pending instruct lands remains open. `bus_addressed.seats_of_sessions()` and `addressed_since()` now support `strict=True` (raising `BusReadError` on unreadable registry, missing `channels/`, or unreadable channel files) so `mandate_cli._check_already_reported()` returns `measured=False` on read failures. When measured and no entry from this session addressed the requester since `declared_at`, a done line matching `_CLAIMS_SENT_ELSEWHERE` (delivery-claim shapes like `"findings sent"`, `"bug report sent to requester"`, `"reported to X"`, `"results are in the room"`, excluding negations and defect-noun `"bug reported to X"`) is refused with exit 3 (pointing at bus send, inline outcome, or `--partial`) without posting, ending the mandate, or stopping the agent. Held by `test_b302_done_refuses_unverified_claim_that_findings_were_sent` (`tests/unit/test_fleet_work_agent_done.py`).
- **reported:** 2026-12-03 by a consumer project's coordinator over the bus (two FACTs, 11:40 and 11:41): two fresh `sonnet` review agents posted `[done] … GO, 5 minor findings sent to requester on the bus` 30 s after start; no findings message exists, and stop-on-done removed both sessions.
- **measured:** 2026-12-03 in the bus store: each agent's seat wrote exactly ONE file on the whole bus (`channels/<dm room>/<seat>.md`), holding only the `[done]` line (11:39:04 and 11:40:03). `mandate_cli.py` `done` computes `already_reported(record, requester)` and uses it only to choose `--quiet`; a done whose agent never addressed the requester proceeds to `store.end` and `_stop_label` all the same. The reporter's first observation adds that the first agent acted before its instruct brief arrived (instruct outcome at-turn-end), which is a second, separate shape.
- **fixed when:** a `done` whose agent never addressed its requester, and whose line refers to a result sent elsewhere ("sent", "on the bus", "findings"), is refused or carries the result itself — a test holds that such a done does not stop the agent — and a decision is recorded on whether a start with a pending instruct holds "begin now" until the brief lands.

### B-301 — `set-project init --dry-run` in an unregistered repository registered it, set it as default, and ran `openspec init` in it
- **state:** fixed 2026-12-03 (this commit). `cmd_init` (`bin/set-project`) prints "Would register '<name>' [and set it as default] (dry run — registry not changed)" in place of the registry write, and "Would initialize OpenSpec (dry run — openspec init not run)" in place of `openspec init`. Every other init step was already `DRY_RUN`-aware. Test: `test_init_dry_run_in_an_unregistered_repo_writes_nothing` (`tests/unit/test_set_project_register.py`) fails with `bin/set-project` reverted (registry gained the entry) and passes with the fix; file: 12 passed.
- **reported:** 2026-12-02 by a consumer-family coordinator over the bus: `init --project-type aiplus --dry-run` in a scratch repo printed "Project '<name>' registered" and wrote it to `projects.json`.
- **measured:** reproduced 2026-12-03 on 499d23d6 with an isolated `XDG_CONFIG_HOME`: an empty registry became `{"projects": {"repo": …}, "default": "repo"}`, and `git status --porcelain` showed `?? .claude/` and `?? openspec/` — `openspec init` wrote `openspec/config.yaml` plus its own skills and `/opsx` commands. The reporter saw only the first of the two writes.
- **fixed when:** an `init --dry-run` in an unregistered repository leaves the registry byte-equal and the repository's `git status` empty (the test above).

### B-300 — the wait detector read `WAITING ON:` only as a turn's first line, while keep-going accepts it on any line, so a declared non-owner wait was sent back to re-ask the owner
- **state:** fixed 2026-12-02 (this commit). `declares_non_owner_wait` (`lib/set_orch/fleet/wait_detect.py`) now matches keep-going's STOP_MARK shape: any line, with a `>`, `*`, `_`, backtick or `-` prefix allowed. A `NEED INPUT:` line, decorated or not, still sends the turn to the classifier. Decision: keep-going's contract wins, because both hooks read one marker. `WAITING ON:` declares a non-owner wait, and a question to the owner carries `NEED INPUT:`. That reverses B-281's "first line only" test case (`"Status first.\nWAITING ON: …"`), which is now a positive case. Tests: `test_waiting_on_on_any_line_is_self_like_keep_going_reads_it_b300` (3 cases) fails with the source stashed by pathspec and passes with it; `tests/unit/test_wait_detect.py` 42 passed.
- **reported:** 2026-12-02 by a consumer project's coordinator over the bus: a turn ending with the keep-going marker `WAITING ON: <fleet agents / a box1 walk>`, with no question to the owner, was told to ask again with AskUserQuestion.
- **measured:** the relay log has `asking for a re-ask` for the same session at 00:08:35 and 01:12:56, and at 01:13:11 `the turn declares a WAITING ON: wait (B-281)`. The transcript shape at 01:12:53: 6 non-empty lines, the marker on line index 1 with no prefix. The re-ask continuation put it on line 0, and only that turn was recognised. keep-going's `STOP_MARK` (set-claude-handoff `templates/keep-going.mjs:47`) is `/^[\s>*_`-]*(NEED INPUT|ALL DONE|WAITING ON)\s*:/im`.
- **fixed when:** a turn whose `WAITING ON:` line is not its first, and that has no `NEED INPUT:` line, is recorded SELF without a classifier call (the test above).

### B-299 — the watchdog's doctor-delta probe hints the MODULE as a per-project finding's owner, so the hint is ignored and the triage model's guess decides where the finding goes
- **state:** fixed 2026-12-02 (this commit). `probe_doctor_delta` now hints the record's `project` when it has one, the module otherwise. Test: `test_doctor_delta_baseline_then_new_fail` (`tests/unit/test_fleet_watchdog.py`) fails with `lib/set_orch/fleet_watchdog/probes.py` stashed by pathspec and passes with it; the control `test_doctor_delta_machine_record_keeps_the_module_hint` passes both ways. Suite: 80 passed.
- **reported:** 2026-12-02 by this session, while answering the set-watchdog request for finding `ac373ab2afa44c68` (`doctor:aiplus:<project>:4 bus`), which arrived at set-core.
- **measured:** `~/.local/share/set-core/watchdog/findings.json` → that finding has `owner_hint: "aiplus"` (a project type, not a registered project) and `triage.owner: "set-core"`. `dispatch.owner_of` (`lib/set_orch/fleet_watchdog/dispatch.py`) uses a hint only when it is a registered project, so the model's guess won. The model's brief also misread the check: "its seat is not answering on the bus". `sac doctor --json` showed 12 live seats for that project. The check actually fails because every bus hook is wired twice: four registry-resolved hook commands in the project's tracked `.claude/settings.json` (classed `settings.json:path`) plus the same four from the devkit plugin, and the room is shared. The fix belongs in that project's tree, not set-core's.
- **fixed when:** a per-project module-doctor fail is dispatched to the project it names (the test above holds the hint).

### B-298 — in forum mode with no notify channel every relay notification becomes its own forum post, between the questions
- **state:** open. Worked around on the owner's machine 2026-12-01 23:27 by setting `relay_discord.notify_channel_id` to the text channel the notifications went to before the switch (the replaced notify command's route, kept in `relay_discord.previous`); the next notification (23:28:34) logged `notify: posted` without "(expires from the board)", so it left the forum.
- **reported:** 2026-12-01 by the owner, with a screenshot of the forum: *„ezek furak ezek a relay uzenetek cardban nincs kerdes"*.
- **measured:** `relay-discord.log` 23:17–23:25: 15 `notify: posted (expires from the board)` lines against 6 question posts — the "Claude is waiting for your input — Bash: …" notifications of every session (a burst after the 23:11 reboot). Each is a "🔔 <agent>" post that nobody can answer from Discord and that stays an hour (`notify_ttl_s`). This is what `openspec/specs/relay-discord-forum-board/spec.md` "Notifications in forum mode" requires, so the spec is what is wrong: fixing it is a spec delta, not a direct commit.
- **fixed when:** `setup` in forum mode with no notify channel either asks for one (or keeps the replaced notify command), or forum-mode notifications go somewhere other than one post each — and a test holds that a notification never creates a forum post unless configured to.

### B-297 — after a hard reset there is no restore path: `set-fleet-owner-restart` only covers an owner restart, and a coordinator whose transcript lost its tail relaunches workers that were already restored
- **state:** open
- **recurrence, 2027-01-01:** restored by hand again after the crash of 2026-12-31 23:59:40: 13 roster entries of the last round (23:59:37) through the restore route, all started, all transcripts intact. One new fault: auto-clear fired on a restored session 40 s after its start (438 k tokens, over its limit) and reloaded a handoff 70 min older than the crash, so the last hour of work was invisible to it until it was told by hand. The restore should hold auto-clear for a session whose handoff is older than its transcript.
- **reported:** 2026-12-01 by the user ("volt egy reset visza kel alitani az agenteket és a munkát"), measured by this session while restoring.
- **measured:** `last -x` → boot 23:11 with no shutdown record (the 20:11 one had one). `set-fleet-owner-restart --status` → "no restart has been reported yet": it snapshots LIVE agents, so after a reboot it has nothing to snapshot. The roster held the answer: 17 entries with `last_seen` = 23:00:17, the last round before the freeze (no transcript under `~/.claude/projects` was written after 23:00:17). Restored by hand: one `POST /api/fleet/roster/<project>/restore` per project with those keys, then `owner_restart.wake()` — 14 started, 14 woken. Three faults on the way: (1) two transcripts ended in an all-NUL line (2974 and 891 bytes; ext4 extended the file but lost the data block), one of them a coordinator whose last valid entry was 22:00:12 although it was live at 23:00:17; (2) one entry (a session after `/clear`) had no transcript at all, its predecessor was the pre-clear conversation (B-288 shape), so neither was resumable as the live one; (3) the coordinator with the cut transcript, woken at 23:16, started two NEW workers at 23:17:39–41 for tasks whose original workers had just been restored, so two agents ran each task in one tree until it was told and stopped them at 23:18:35 (owner journal). Separately, a pending `set-fleet-ask` started a fresh desk at 23:15:53 before the restore, so the restored desk came back renamed `-r2`.
- **fixed when:** a `--after-reboot` mode (or equivalent) restores the roster entries seen in the last round before the boot time, in one round, and its report names (a) every transcript with a non-JSON tail line, stripped with a backup, (b) entries skipped for no transcript, and (c) the restored workers per coordinator in the wake line — so a coordinator is told which of its workers are back before it decides to relaunch them. A test holds: given a roster whose last round precedes the boot, the plan selects exactly that round's entries.

### B-296 — a Discord answer is written for a call the fleet already released, inside the bridge's two-minute grace
- **state:** closed 2026-12-01 (this commit). **Fail direction, measured by reading the readers:** the hook stops reading `answers/` once it releases, so the bridge acked "Recorded" for an answer nothing was waiting for — a false success while the question sat in the terminal; and a released call is PARKED with the session and tool-use ids its call id is made of (`question_relay.relay` → `park`, `call_id` is deterministic), so a later switch-on pull-in (`relay_backfill`) reused the same call id, found the stale file and typed it in without the owner seeing it re-asked. **Fix:** `relay_discord.released_ids()` reads `parked/`; a post whose call is parked and not in `waiting/` is stale at once, so a decided answer takes `_deliver_late` (held, typed with the late banner), never an answer file. The grace stays only for its own case, a post whose hook has not written `waiting/` yet. Tests: `test_an_answer_inside_the_grace_after_the_release_is_delivered_late` (fails with the parked check mutated to `False`, measured), plus the unparked-call, pulled-in-call and unreadable-parked cases; bridge suite 118 passed, relay suites 627 passed.
- **reported:** 2026-12-01 by this session, during the board's live test.
- **measured:** `relay.log` 22:39:39 `question relay [532bb59f]: released from the fleet` then `left to the terminal; parked for a switch-on`; `relay-discord.log` 22:39:58 `relay discord [relay-532bb59f-29adac10#Q1]: answer written (reaction)` — the same call. `_poll_one` treats a post as live while its call id is in `waiting/` OR the post is younger than `GRACE_S` (120 s), so an answer can land after the release. The same code path exists in log mode.
- **fixed when:** either a test shows nothing acts on an answer file whose call was released (then: not-a-defect), or the bridge routes such an answer through the late-answer path (`_deliver_late`) and a test holds it.

### B-295 — keep-going lets every stop through in a bus-enrolled session, because it counts the standing `sac wait` inbox watch as background work
- **number:** written as **B-294** in set-core `4ad73e01`…`44c0b89c` (local hashes before the rebase: `3807368c`…`8932011c`), set-claude-handoff `68aba7e` and aiplus-devkit 0.27.7 (`ed04fea`). Another checkout pushed its own B-294 (the watchdog stale-after-downtime entry) first; this one was renumbered at the rebase, history not rewritten.
- **state:** fixed 2026-12-01. Rollout to the aiplus family done the same evening: aiplus-devkit 0.27.7 (`ed04fea`, tag `devkit-v0.27.7`) re-vendored from `68aba7e` with its three local patches; `installed_plugins.json` shows 0.27.7 for the reporting project's main tree and every aiplus-* tree; the cached 0.27.7 `decideStop` returns `block` for a stop with only the watch running (measured with `node -e`). Running sessions pick it up on restart; the reporting project's worktrees stay at their own versions. Source fix: `set-claude-handoff` `68aba7e` (owner chose "fix it there" after `set-fleet-ask` answered `not sent — not-on-bus`): `ownBackgroundWork()` drops a task matching `STANDING_WATCH`; new test blocks a stop with only the watch running, fails 26/27 with the filter removed, suite 243/243 restored. set-core's own copy synced in this commit. **Not yet live where the report came from:** the aiplus family runs the aiplus-devkit plugin's vendored copy (three local patches, re-vendored by hand per its `SOURCE`), asked of `aiplus-platform`. 43 registered trees carry a `.claude/hooks/keep-going.mjs` identical to the previous template; set-doctor's `templates not current` names them where settings call that copy.
- **reported:** 2026-12-01 by the owner (screenshot of a consumer session that stopped after a research step with planned next steps, asking "te most nem dolgozol? auto answer nem mukodik?"), traced by the set-core desk.
- **measured:** the consumer's `.set/handoff/keep-going.log` at 2026-12-01T19:57:05Z: `allow eded2272  1 background task(s) running — their notification wakes the session`. The session transcript shows that at that moment the dictation capture had completed (19:47:39Z) and the subagent had finished (19:48:35Z); the only background task left was the inbox watch started at 19:44:01Z (`sac.mjs wait --once`). Since 2026-11-24 that log has 351 decisions: 285 `allow … background task`, 16 `block`, 18 `allow … message says`. `keep-going.mjs:88` (`decideStop`) allows on any `backgroundTasks.length`; `lib/set_orch/fleet/wait_detect.py` already filters the same watch with `STANDING_WATCH` (`\bsac(?:\.mjs)?\b.*\bwait\b`), keep-going does not. The relay side behaved as designed: `relay.log` 20:57:07 `continued turn after a re-ask; verdict DONE, no second re-ask` — the turn held no question, so auto-answer had nothing to answer.
- **fail direction:** silent stop. A session with work left halts and waits for a human, in every session that armed the inbox watch — i.e. effectively every enrolled session.
- **fixed when:** `decideStop` ignores a background task whose command matches the standing-watch pattern, a `keep-going.test.mjs` case with only that task returns `block` (and fails with the filter removed), and set-core's copy is re-synced.

### B-282 — the permission verdict pass's "never auto-allow" floor misses MCP tool names and common destructive shell forms, and its judge sees only a 120-char excerpt
- **state:** fixed 2026-11-29 (this commit); **the pass stays OFF until the owner switches it back on.** The fix: an ALLOW-list (`AUTO_ALLOW_TOOLS` = Bash, Read, Grep, Glob; an MCP tool, Write/Edit, WebFetch and everything else always go to the human). `SHELL_DANGER` covers the shell forms the language families miss. The judge sees the whole command, and one over `JUDGE_COMMAND_MAX` (4000) is not judged. The judge launch is lean (`--strict-mcp-config`, `--setting-sources ''`, `--no-session-persistence`). 29 new test cases: 26 fail with `permission_verdict.py` stashed by pathspec, and the 3 the old floor already caught stay as controls. 61 passed with the fix. **Earlier mitigation, 2026-11-29 ~11:20:** `permission_verdict.enabled` switched from `true` to `false` in local config (`set-config set permission_verdict.enabled false`; `permission_verdict.enabled()` → `False`). Until then 3 asks had reached it, all excluded by the pattern check and left to the human (`relay.log`, `permission-verdict-counts.json`), so nothing had been auto-allowed.
- **reported:** 2026-11-29 by an independent Sonnet review of `af27a910` (the owner asked for a check of the night's GLM-written commits), re-measured by this session.
- **measured:** `outward_hits([...])` returns `[]` for `mcp__claude_ai_Gmail__send_message`, `mcp__github__push_files`, `mcp__stripe__create_payment`, `rm -fr /x` and `gh pr merge 3`, and `['push']` for `git push origin main`. The word-start lookbehind in `lib/set_orch/fleet/auto_answer.py:497` treats `_` as a word character. The judge sees `_excerpt` (120 chars, `permission_verdict.py:243`), a Write/Edit path without its content, or a bare MCP tool name. It also runs without `--strict-mcp-config` / `--setting-sources ''` (`permission_verdict.py:298`).
- **fail direction:** ALLOW. Once enabled, an outward or destructive call rests on a model's guess about input it cannot see.
- **fixed when:** the floor matches the tool name AND the full arguments (MCP `send|push|payment|delete|merge|publish|create_*`, the `rm -r -f` / `git clean -fdx` / `git branch -D` / `gh pr merge` / `curl -X POST` / `curl|sh` forms), the judge sees the whole input, the launch is lean, and a test holds each of the measured misses as a block. Re-enable only after that.

### B-283 — the agent push gate judges the fetch URL and the upstream, not the remote git actually pushes to (B-271's fix opened four push shapes)
- **state:** fixed 2026-11-29 (this commit). `push_target_args()` resolves the PUSH target the way git does: `get-url --push --all`, `--repo=`, and for a bare push `branch.<b>.pushRemote` → `remote.pushDefault` → `branch.<b>.remote`. A `-c`/`--config-env` in the invocation, any `insteadOf` rewrite, more than one push URL, or no resolvable remote judges ALL remotes. The scanner's own `--push-remote` resolution reads the push URL too. Six new tests (pushurl, `-c`, pushDefault, pushRemote, `--repo=`, pushInsteadOf) fail with the two `bin/` files stashed by pathspec (6 failed, 9 passed) and pass with them. A positive control (a bare push to the tracked private origin passes) holds either way. Both leakscan suites: 149 passed. Was: a regression from `1b339ff3` (B-271). The git pre-push hook layer still saw the real target URL, so a human push stayed guarded; the agent-side PreToolUse gate was the one that opened.
- **reported:** 2026-11-29 by an independent Sonnet review of `1b339ff3`.
- **measured:** `bin/set-hook-leakscan` `url_of()` runs `git remote get-url <name>` without `--push`. `--repo=` is skipped as an option (`:276-283`) and `@{u}` is used instead of `pushRemote` / `pushDefault` (`:303-310`). The reviewer's probes: `remote.origin.pushurl` set, `-c remote.origin.pushurl=…`, `remote.pushDefault=mirror`, and `git push --repo=mirror` with an upstream all exit 0, where the old aggregate blocked them.
- **fail direction:** ALLOW, on the leak gate of a public repository.
- **fixed when:** the gate resolves the push URL the way git does (`get-url --push`, `pushRemote` → `pushDefault` → upstream, `--repo=`), and a test holds each of the four shapes as a block while B-271's private-origin case still passes.

### B-284 — B-266's hold never fires in production: it matches the bare reason `not-on-bus`, the real asker reports `not sent — not-on-bus: …`
- **state:** fixed 2026-11-29 (this commit). `static_failure()` reads the reason code inside `not sent — <code>: <detail>` and `held: <code>`. A new test drives the REAL `set_fleet_ask` with the refusal text measured live today. Three ticks gave **3 asks** with `dispatch.py` stashed by pathspec (the production bug reproduced) and 1 with the fix. The old bare-string test passes either way, which is why it never caught this. Watchdog suite: 75 passed. Was: B-266 marked closed (`906f0fe1`) on a test that faked the reason string.
- **reported:** 2026-11-29 by an independent Sonnet review of `20828d7a`, checked by this session in the code.
- **measured:** `lib/set_orch/fleet_watchdog/dispatch.py:121` matches `reason in (r, f"held: {r}")`. `lib/set_orch/fleet/ask_cli.py:154` prints `not sent — {reason}: {detail}`. The test feeds `{"reason": "not-on-bus"}` (`tests/unit/test_fleet_watchdog.py:762`), a shape the real asker never returns.
- **fail direction:** noise. One failed engagement per tick continues, exactly what B-266 measured.
- **fixed when:** a test drives the real `set_fleet_ask` failure text through `dispatch_ready` for two ticks and asserts one engagement.

### B-294 — the watchdog's first tick after the machine was off reports the watchdog itself as stale, because the doctor it runs judges it by the tick before the downtime
- **state:** fixed 2026-11-30 (this commit). Filed as B-293 at first; renumbered on rebase, because the pushed relay entry had claimed that number. The doctor-delta probe runs `set-doctor --json` with `SET_WATCHDOG_TICK_AT=<now>`; `check_watchdog` counts that running tick as the freshest one. A plain `set-doctor` (no such variable) is unchanged, so a watchdog that really stopped still fails. New tests: `test_a_running_tick_counts_as_the_freshest_tick` (`tests/unit/test_doctor_watchdog.py`) and `test_doctor_delta_tells_the_doctor_a_tick_is_running` (`tests/unit/test_fleet_watchdog.py`) fail with the two source files stashed by pathspec and pass with them; the stale-log control passes both ways. Both suites: 88 passed.
- **reported:** 2026-11-30 by set-watchdog (finding `doctor-delta` 8778c637446aa2e0, triaged "real"), checked by the set-core desk.
- **measured:** `journalctl --list-boots`: the previous boot ended 00:53. `ticks.jsonl`: the last tick before it at 00:51, the next at 12:19:49 (the first after boot). The journal shows that tick reopening 8778c637446aa2e0 at 12:20:02. `check_watchdog` reads the last record in `ticks.jsonl`, and a tick writes its record only when it ends, so from inside that tick the newest record was 11.5 h old → `fail` ("min ago, expected every 5 min"). `set-doctor --json` run by hand at 12:21 → `ok`, "last tick 2026-11-30 12:19". The log says *reopened*, so earlier boots did the same.
- **fail direction:** noise: a false "watchdog stale" after every downtime longer than 15 min, which costs a GLM triage and a desk dispatch. It never misses an outage, because a stopped watchdog runs no tick to send the variable.
- **fixed when:** the first tick after a downtime opens no `doctor:-:-:watchdog` finding, and a test holds that.

### B-293 — a turn that ends `NEED INPUT:` while the session has background work of its own is recorded SELF, so the owner's question never reaches the relay
- **state:** fixed 2026-12-01 (this commit). `wait_detect.decide` skips the background-task shortcut when the message carries a `NEED INPUT:` line and lets the classifier decide, the contract B-281 already honours for `WAITING ON:`. New test `test_a_need_input_question_is_classified_even_with_own_background_work_b293` in `tests/unit/test_wait_detect.py` fails with the guard mutated to `if False:` and passes with it; the suite runs 39 passed.
- **reported:** 2026-12-01 by the owner (dictated): a client mail with a half-finished video went out on a bare yes. Traced by the set-core desk with the sending project's seat.
- **measured:** the sending session ended its turn at 2026-11-30 12:58:34 with a prose question that began `NEED INPUT:` (a send confirmation bundled with three other confirmations). `relay.log`: `wait detect [<sid>]: 2 background task(s) of its own running (monitor,shell); not a wait on the user`, then only a 201-char `question relay notify … delivered`. The decision log has no record for the session before 23:59. The owner's „igen, igen, iegn” came as a typed terminal turn at 23:42:51, 10 h 44 min later, and the agent sent the mail 6 s after that. The bundling and the self-stamped approval were fixed on the mail lane's side (its f895db3). This entry is the relay half only.
- **fail direction:** silent — the owner's question is hidden from the channel and the board for as long as any monitor or shell of the session runs. The answer then comes late and out of context.
- **fixed when:** a Stop payload whose message has a `NEED INPUT:` line goes to the classifier even with own background tasks, and a test holds that.

### B-292 — Opus 5.5 seats run at `medium`, not the `high` the owner decided to keep; the record says the machine file sets `claude-opus-5-5` high, and it does not
- **state:** closed 2026-11-29 by the owner's decision (question relay: "Keep medium"). The machine file stays as it is: Opus 5.5 runs `medium`, which is what Anthropic recommends for it. R5's „Maradjon high" is superseded, and F3 is corrected in the practices review.
- **reported:** 2026-11-29 by set-core#9e26c51d, while answering the owner's "do we use tg's smart effort handling?".
- **measured:** `~/.claude/settings.json` has top-level `effortLevel: medium` and `modelSettings` keys only for `claude-opus-5` and `claude-fable-5` (both `high`); no `claude-opus-5-5` key. This session's own transcript (`claude-opus-5-5`, Claude Code 2.1.332) records `output_config.effort: "medium"` and `perTurnEffort: "medium"` on every request. `docs/research/claude-practices-review-2026-11-28.md` F3 states the opposite, and R5's „Maradjon high" was decided on that statement.
- **fail direction:** quiet — the seats run cheaper than the decision says; a cost or quality comparison built on "every Opus seat is high" measures a different setup.
- **fixed when:** the owner has chosen, the machine file says what was chosen for `claude-opus-5-5`, a fresh Opus 5.5 session's transcript shows that effort, and F3 says what the file holds.

### B-291 — the watchdog's first tick after the user manager starts reports set-web "does not answer" because it reads the API one second before set-web listens
- **state:** fixed 2026-11-29 (this commit). `fleet_payload()` retries a REFUSED connection 3× at 5 s (`REFUSED_RETRIES`, `REFUSED_WAIT_S` in `lib/set_orch/fleet_watchdog/probes.py`); a timeout or any other error is reported at once, as before. New tests in `tests/unit/test_fleet_watchdog.py`: the startup-window test fails with `probes.py` stashed by pathspec and passes with it; the still-refused and no-retry-on-timeout controls pass both ways. Watchdog suite: 78 passed.
- **reported:** 2026-11-29 by set-watchdog (finding `service-health` 9113a64ede7d4915, triaged "real"), checked by the set-core desk.
- **measured:** journal: `systemd[4356]: Started set-web.service` and `Started set-watchdog.timer` + `Starting set-watchdog.service` all at 15:53:30 (a new user manager; the previous one was pid 3169). The tick logged `shared input fleet unreadable: URLError` at 15:53:30; uvicorn logged `Started server process` at 15:53:31. `set-web` NRestarts=0, active since 15:53:30; `curl 127.0.0.1:7400/api/fleet/agents` → 200 a minute later. One failed read opened three findings (service-health fail + two "could not read fleet payload" warns) and cost an 84 s GLM triage and a desk dispatch.
- **fail direction:** noise — a false "service down" that starts a desk; never a missed outage (a server that stays refused or hangs is still reported).
- **fixed when:** a refused first read followed by an answer produces no service-health finding, and a test holds that.

### B-290 — a project taken in with `set-project init` is left without the question relay's hooks, so its questions stay in its terminal
- **state:** fixed 2026-11-29 (this commit). `cmd_init` now runs `set-relay-wire <root>` itself, the step `cmd_register` already took (`--dry-run` under a dry run), instead of relying on the manager POST. Proved in isolated `HOME`s on a fresh git repo, manager unreachable: with the change `.claude/settings.local.json` gets the four hook events and `unwired_projects()` returns `[]`; with `bin/set-project` from HEAD (a worktree) no `settings.local.json` is written and the same check names four missing hooks.
- **reported:** 2026-11-29 by the owner (fleet header screenshot: "Not wired — … <project> missing set-hook-notify-relay, set-hook-permission-relay, set-hook-continue-relay, set-hook-relay-supersede"; „<project> nem lett fleet-be regelve?").
- **measured:** the project was registered at 14:31Z by `init` (registry entry carries `addedAt`, no `deploy` key). `init` writes `.projects[$name]` itself and THEN posts to `POST /api/projects`, whose wiring step (`api/projects.py`, `_qr.wire_project`) sits after an early `return {"status": "exists"}` — the entry `init` just wrote — so it never ran. Only the two hooks the tracked `settings.json` carries (question relay, wait detect) were present. Repaired for the project by `set-relay-wire <path>` at 16:34; `set-relay-wire --registered --dry-run` → "nothing to wire", `GET /api/fleet/question-relay` → `unwired: []`.
- **fail direction:** silent — the relay reads ready, the project's permission prompts, notifications and continue prompts never reach the channel.
- **fixed when:** `set-project init` on a new project leaves `unwired_projects()` empty for it without the manager running.

### B-289 — the machine's provider config does not hold the routing the record says was applied: every desk, the customer-content trees too, resolves to `glm / glm-5.3-flash`
- **state:** open. Worked around 2026-11-29 13:25 on the owner's go (*„Yes, set it back to anthropic opus and push"*): `default` set to `anthropic / opus` (backup `providers.json.bak-20261129-b289-default-anthropic`); `/api/fleet/providers?project=<p>` now answers `anthropic / opus`, `machine-default`, for the three set-* desks and a family tree. Open for the cause (what put the 11-23 file back) and the probe.
- **reported:** 2026-11-29 by this session, checking whether the 2026-11-28/29 review summary is applied.
- **measured:** `~/.config/set-core/providers.json`: mtime `2026-11-23 10:13:43.076922991`, the same nanosecond as `providers.json.bak-20261123-101343`. `default` = `glm / glm-5.3-flash`, `projects` = `{}`. None of the three backups the review names (`…bak-20261128-glmdesks`, `…bak-20261129-glm53desks`, `…bak-20261129-desks-back-anthropic`) exists. `curl localhost:7400/api/fleet/providers?project=<p>` answers `glm / glm-5.3-flash`, provenance `machine-default`, for set-core, set-agent-comm, set-claude-handoff AND a family tree. The review's 11:03 entry says the same call answered `anthropic / opus`, and its 11-28 entry says a family tree answered `anthropic / opus`. So either those edits went to another config dir (`SET_CONFIG_DIR` / `XDG_CONFIG_HOME`), or something put back the 11-23 file with its timestamps.
- **fail direction:** routes to GLM. A fleet-started desk of a tree whose family rule forbids GLM on customer content would start on GLM, and the set-* desks would code on flash after the owner moved coding back to Opus/Sonnet.
- **fixed when:** `/api/fleet/providers?project=<each>` answers what the record says (`anthropic / opus` for the set-* desks and the family trees), and a test or probe catches a resolved GLM default for a tree that forbids it. The watchdog's doctor-delta could carry that probe.

### B-288 — a second restore round resumes a session a second time once the first resume has auto-cleared
- **state:** fixed 2026-11-29 (this commit). `discovery.live_session_ids()` also counts the `--resume X` / `--resume=X` / `-r X` / `--session-id X` target of every live agent process as bound, so a cleared process keeps its lineage. It only adds ids, the safe direction for every caller (restore, the owner's resume refusal, the roster `running` counts). New tests in `tests/unit/test_fleet_waiters_platform.py`: the binding test fails with `discovery.py` stashed by pathspec and passes with it; its negative control (unreadable argv keeps the record answer) passes both ways. Fleet suites: 73 passed; the two other failures under `-k "fleet or roster or owner"` (`test_a_recorded_origin_outranks_ancestry_and_says_which_it_is`, `test_a_rename_carries_the_record_and_the_layout`) fail without the change too.
- **reported:** 2026-11-29 by this session, after the owner-approved `set-agent-owner` restart.
- **measured:** the restart script ran `POST /api/fleet/roster/{project}/restore` twice, 36 s apart (12:10:46, 12:11:22). Between the rounds two of the restored sessions auto-cleared: the native record `~/.claude/sessions/<pid>.json` of pid 1022552 (launched `--resume d0a65016…`) named `43808a6f…`, and pid 1025405 (`--resume c614bb14…`) named `d04815e9…`. `live_session_ids()` reads only the record's `sessionId`, so round 2 found the old ids free and started `…-r2` scopes resuming them again (pids 1033739, 1034656) — two processes on one conversation. Both duplicates were stopped by hand at ~12:12 (`systemctl --user stop` on the two `-r2` scopes).
- **fail direction:** a silent fork — two agents act on one conversation's state; exactly what the restore's liveness check exists to prevent.
- **fixed when:** a live process launched with `--resume X` keeps X in `live_session_ids()` after its record names a new session id, and a test holds that.

### B-287 — a relayed question that another PreToolUse hook denies loses the owner's channel answer, and the agent asks the identical question again
- **state:** closed (2026-12-26). `question_relay._relay()` now caches each channel-answered `AskUserQuestion` under `base/recent/<session>__<q_key>.json` (mode `0600` via `_write_json_private`, keying on question text, `header`, `multiSelect`, and option `label`+`description`) for `REASK_CACHE_TTL_S` (600 s, pruned in `prune_answers()`). On an identical re-ask from the same session within the window, `_take_recent_answer()` replays ONLY when the transcript positively proves `prev_tool_use_id` received an `is_error: true` PreToolUse hook denial (`_previous_call_denied_by_hook`), and consumes the cache atomically (`unlink()` without `missing_ok`, refusing replay on `OSError`) so missing/evicted transcripts, succeeded calls, non-hook errors, and concurrent reads never replay. Held by `test_b287_identical_reask_after_hook_deny_reuses_channel_answer_without_second_handover` (`tests/unit/test_question_relay.py`).
- **reported:** 2026-11-29 by the owner (*„van hogy egy kérdést 2x ad fel az auto relay... mar sokadjára latom"*), measured by this session.
- **measured:** Claude Code runs every matching PreToolUse hook in parallel, and a deny from any of them wins. In one case on 2026-11-29: `AskUserQuestion` at 11:03:03 was relayed (`relay-894a5984-78a74cfa`), the owner answered on the channel at 11:07:39, and the tool result at the same second was another hook's deny (a family "search the knowledge base first" gate in the consumer's settings). The agent searched, then re-asked the identical text at 11:08:07, which was relayed again. Transcript scan over 7 days: **21** identical re-asks after an `AskUserQuestion` hook denial, all from that one gate. Of the 16 with timestamps, **11** were held by the relay for more than 30 s before the deny arrived. 4 of those 11 were released unanswered at 3300 s, and in the rest the owner's answer was discarded. The other 5 were denied at once. Recipe: pair each `AskUserQuestion` tool_use with its tool_result, keep the ones whose result is a `PreToolUse:AskUserQuestion hook error`, and match the next `AskUserQuestion` of the session on identical question text.
- **fail direction:** the owner's work is wasted and the same question reaches the phone twice. An answer the owner gave never reaches the agent.
- **fixed when:** an identical re-ask from the same session, within a window after the channel answered it, is answered from that stored answer without a second hand-over. A test drives deny → identical re-ask and asserts one hand-over and the stored answer returned. The consumer-side gate is asked separately: a "search first" nudge that denies in parallel with a holding hook should be advisory context, or decide before the relay holds.

### B-286 — `test_a_carrier_killed_mid_wait_removes_its_record` is flaky: the waiting record sometimes survives the carrier's kill
- **state:** closed (2026-12-26). The underlying signal window during the verdict pass was fixed on 2026-12-05 (the `try: ... finally:` in `question_relay.permission` opens immediately after `hand_over_one`, held by `test_a_signal_during_the_verdict_pass_still_removes_the_record`), `test_a_carrier_killed_mid_wait_removes_its_record` waits for `proc.wait(timeout=10) == 0`, and `hand_over_one` now logs before `_write_json(waiting_path(...))`, narrowing the post-write signal window to no-I/O statements for the permission and continuation carriers. Measured: 20 of 20 consecutive runs of `pytest tests/unit/test_permission_relay.py -k carrier_killed` passed on `itldev1`.
- **reported:** 2026-11-29 by this session, while fixing B-282.
- **measured:** `pytest tests/unit/test_permission_relay.py -k carrier_killed` gave 2 passed on `24514dfb`, but 1 failed / 1 passed on `e59ef2ce`, a docs-only commit with identical code. It gave 2 failed three times in a row on HEAD, with or without the B-282 change. The assertion: `state/waiting/<id>.json` still exists after the SIGTERM/SIGINT kill.
- **fail direction:** a red test that is not a regression. It trains people to ignore the suite, and a real leftover waiting record would look the same.
- **fixed when:** the test waits for the carrier's exit (not a fixed sleep) before asserting, and passes 20 of 20 runs.

### B-285 — B-272's subagent-model override is lost on GLM fleet starts that carry a mandate, and B-272's register entry was deleted instead of closed
- **state:** fixed 2026-11-29 (this commit). `launch_args()` decides per flag: `--settings` is always added, and any other flag only when the caller did not pass it. `merge_settings_args()` folds every JSON `--settings` into one at the first one's place: an earlier value wins on a shared key, dicts merge, and lists append, so the mandate's hooks survive. A settings FILE path is left alone and logged. It is applied on the final argv in the owner's start and resume (after the mandate), `set-glm`, `set-verdict`, the permission verdict launch and the auto-answer fork. Five new tests, including a GLM fleet start with a mandate through the real `_do_start`, fail with the six code files stashed by pathspec (5 failed) and pass with them. Related suites: 370 passed. ⚠ **Not live for fleet-started agents until `set-agent-owner.service` restarts** (running since 2026-11-23); a per-call launcher (`set-glm`, `set-verdict`, the dashboard's fork after its 11:11 restart) has it now.
- **reported:** 2026-11-29 by an independent Sonnet review of `129495fe` + `26054eee`.
- **measured:** the plan's `--settings` (the override) is followed by the mandate's own `--settings` (`lib/set_orch/fleet/ownerd.py:673` then `:683-689`; resume `:798` then `:812-815`; `mandate_delivery.py:110`). The CLI keeps only the last `--settings`. Adding `--settings` to `plan.args` also couples it to `launch_args`' all-or-nothing rule: a caller's `--settings` drops `--autocompact`, and a caller's `--autocompact` drops the override (`resolver.py:185-187`). Separately, `grep -n '^### B-272' openspec/bugs/README.md` returns nothing: the heading was removed in `093b923e`, against this file's "closed, never deleted" rule.
- **fail direction:** a GLM subagent recorded as `claude-sonnet-5-5` again. Measurements by model name lie, which is exactly what B-272 was about.
- **fixed when:** the override survives a mandate start and a resume (one merged `--settings`), a test holds both, and B-272 is restored here as a closed entry citing `129495fe` and this one.

### B-272 — in a GLM session, a subagent is recorded as `claude-sonnet-5-5` while the GLM endpoint answers it, because the machine-wide `CLAUDE_CODE_SUBAGENT_MODEL` outranks the provider's alias map
- **state:** closed (`129495fe` for set-glm and plain launches; completed by B-285 for fleet starts with a mandate, for a caller's own `--settings`, and for the auto-answer fork). Restored 2026-11-29: `093b923e` DELETED this entry instead of closing it, against this file's rule. ⚠ The fleet owner daemon (`set-agent-owner.service`, running since 2026-11-23) holds the old code, so for fleet-started agents neither fix is live until it restarts. Reported 2026-11-29 by set-core#0cd8097e, after the owner pointed out that the model routing had changed.
- **measured:** `~/.claude/settings.json` gained `"env": {"CLAUDE_CODE_SUBAGENT_MODEL": "claude-sonnet-5-5"}` on 2026-11-28 23:56. Run: `set-glm -p 'Call the Agent tool once with subagent_type "general-purpose" … PONG'` with `--output-format json`. Result: `PONG`, and `modelUsage` keys `["claude-sonnet-5-5","glm-5.3-flash"]`. The session's `ANTHROPIC_BASE_URL` is the GLM endpoint, so the subagent request carrying the Anthropic id went there. **Assumption, not measured:** that the GLM endpoint then answered with one of its own models. The alternative would be a second endpoint, and nothing configures one.
- **fail direction:** **false value.**
  1. A GLM desk's transcripts and usage say "Sonnet" for GLM work. A measurement by model name over-counts Anthropic, and it would also count a GLM verdict as a Sonnet one, which is the exact case the routing rule forbids.
  2. The provider's alias map is bypassed. `ANTHROPIC_DEFAULT_SONNET_MODEL` no longer decides what a GLM subagent asks for.
- **fixed when:** a GLM launch either (a) unsets `CLAUDE_CODE_SUBAGENT_MODEL`, or (b) sets it to the provider's own alias target. The same run then shows no Anthropic id in `modelUsage`, and the 2026-12-05 check measures by `set-verdict`'s describe line, not by model name. Decide (a) or (b) with the session that set the variable. The settings file is machine-wide, so the fix belongs in the resolver's launch plan, not in the owner's settings.

### B-281 — the wait detector reads a `WAITING ON:` reload line as a wait on the owner and tells the session to re-ask a question it does not have
- **state:** fixed 2026-11-29. `lib/set_orch/fleet/wait_detect.py` `declares_non_owner_wait()`: a turn whose first non-empty line is `WAITING ON:`, with no `NEED INPUT:` line anywhere, is recorded SELF without the classifier. A new test with the real message fails without the fix (1 failed, 37 passed with `wait_detect.py` stashed by pathspec) and passes with it (38 passed). Three negative cases still go to the classifier: the marker beside `NEED INPUT:`, the marker not on the first line, and the marker inside prose.
- **reported:** 2026-11-29 by this session, from its own Stop hook.
- **measured:** a warm-idle reload (the B-277 prompt) ended "WAITING ON: a fleet desk-ek busz-válaszaira és az első valódi 🔴 kérdésre a Discordon." Its only background task was the standing inbox watch, which `own_background_work()` excludes by design. The classifier's recorded verdict for the turn was `WAITING`, read from the relay state's `verdicts/<session>.json`, and the hook returned the re-ask REASON. B-277's verification had said this hook classifies such a wait as SELF. That held for the English fixture and failed on a Hungarian status message that also mentions the owner's review elsewhere.
- **fail direction:** a false question to the owner's phone, and a session pushed to invent one. That is the opposite of what the `WAITING ON:` marker exists for.
- **fixed when:** a `WAITING ON:` first line is SELF without a classifier call, and a `NEED INPUT:` line still reaches the classifier. Both are held in `tests/unit/test_wait_detect.py`.

### B-280 — a request released from a batch hold is interrupted as "past-ceiling" moments after its desk starts on it, because the desk clock counted the hold
- **state:** fixed (this commit). `release()` stores `released_at`, and the takeover's desk-side clocks (idle-not-woken, past-ceiling, the minutes in the interrupt line) start there. The claim grace keeps the send time on purpose: a released hold gets no second grace (fleet-ask-batch).
- **reported:** 2026-11-29 by the user (*„ellenőrizd a relation map-et is esetleg elárul-e hibát"*): the map showed "waiting · 8h" on a request flushed minutes earlier.
- **measured:** `journalctl --user` 07:31:29: `fleet takeover: e-96e1c4f5f09a -> interrupt (past-ceiling; desk=set-agent-comm-desk moved=31.5 cpu=6.1%)`. The request was sent at 23:13, held (`hold_mode: daily`), flushed at 07:30, and the desk had started on it about 90 s before. `decide()` took `age = now - sent_at` (`lib/set_orch/fleet/takeover.py`), so every held request was over the 30-minute ceiling the moment it was released.
- **fail direction:** a working desk's turn is cut with Esc on every batch release, which costs a turn and can lose work in flight. Nothing is lost silently, but the escalation fires on healthy work.
- **fixed when:** `tests/unit/test_fleet_ask_batch.py::test_a_request_held_overnight_is_not_past_the_ceiling_when_its_desk_starts_on_it` and `tests/unit/test_fleet_takeover.py::test_the_desk_clock_of_a_released_hold_starts_at_the_release` pass. Both fail on the previous `engagement.py` and `takeover.py`, checked with a pathspec stash. The map's age label still counts from the send, and that is the asker's wait, so it is honest. The spec (`engagement-takeover`: "older than the hard ceiling") is read as the time since the desk could see the request.

### B-279 — `sac send` into a pair room the sender is not part of succeeds, and then the sender's `sac wait` dies on that room
- **state:** fixed 2026-11-29 in set-agent-comm `6ee45c4`: the outsider's knock still delivers and wakes the addressee, but it no longer adds the room to the sender, and a watch skips an unreadable room. **Verified by this session** in the same scratch bus: an outsider sent into a pair room `--to` one of its seats (the receipt says the room is NOT added), and its own `sac wait --once` kept running (timeout 124). With 497afc9, the same watch exits 1 at once with the pair-room message.
- **reported:** 2026-11-29 by this session, while waking a stalled agent for B-276.
- **measured:** `sac send dm-<a>--<b> FACT "…" --to <a's seat>` from a third project's seat delivered (the addressee's watch exited within 20 s). This session's next `sac wait --once` exited 1 at once: *"'dm-<a>--<b>' is a channel between two seats and '<this seat>' is not one of them"*. The watch takes the seat's membership, and the send had added the room to it. `sac part <room>` cleared it, and the re-armed watch kept running.
- **fail direction:** the watch dies loudly, but in a background shell. A session that does not read the exit code stops receiving mail silently.
- **fixed when:** either the send is refused as the read is (pointing at `sac dm` or `--to` in the sender's own room), or it does not add the room to the sender's waking set; a watch never exits on a room it cannot read.

### B-278 — a session ends with ALL DONE and "nothing needs a decision" while an item is blocked by a limit only the owner can lift, so the question relay never sees the decision
- **state:** rule half fixed upstream, not yet deployed. The `ALL DONE:` convention is the AI+ family's (`aiplus-working-rules.md`, devkit `keep-going`). The family base's `76b2645` (devkit 0.27.1, on its origin/main, NOT tagged; the owner reviews before the tag) adds "a blocker only the owner can lift is a question, never an ALL DONE line" (AskUserQuestion with the recommended option first, or a `NEED INPUT:` line), and a keep-going patch that pushes back once on an ALL DONE naming a blocker. **Verified by this session** on 2026-11-29 by reading the commit: the clause is at `.claude/rules/aiplus-working-rules.md:42`, with the same 6 lines in the devkit's deployed template. Devkit tests 157/0 are the desk's report and were not re-run here. **Still open:** the deployed copy has to reach the family trees at the devkit tag, and the "fixed when" reload (a reload of the same situation produces a relayed AskUserQuestion) has not been measured. The desk notes that set-claude-handoff's own keep-going may want the same patch.
- **reported:** 2026-11-29 by the user (a screenshot of a consumer desk's tile; the owner then typed the decision by hand), measured by this session.
- **measured:** the session's last turn lists "The 22 refusal sentences: need a new OpenSpec change. There are already 6 active changes against a limit of 5" under `ALL DONE:`, after the line "Nothing that still needs a decision from you came up." The owner's next input lifted the WIP limit for that one change. A WIP-limit exception is the owner's call, so this was a question reported as a blocker. The relay is driven by `AskUserQuestion` and the wait detector (`set-hook-wait-detect`); an `ALL DONE` turn produces neither, so nothing reached the phone.
- **fail direction:** silent stall. The work waits for an event that only the owner can cause, and the owner is never told.
- **fixed when:** the rule that defines `ALL DONE:` says that a blocker the owner can lift (a WIP limit, a budget, a policy exception) is asked as a question with options, never listed under `ALL DONE`; and a reload of the same situation produces an `AskUserQuestion` that the relay delivers.

### B-277 — the warm-idle reload prompt says the session was "waiting for the user" and forbids continuing, even when its handoff says it waits on a running agent
- **state:** fixed 2026-11-29 in set-claude-handoff `15945c9`: the prompt opens with `IDLE WAIT RELOADED`, lets the handoff decide, and ends a non-owner wait on a `WAITING ON:` line after re-arming it. `keep-going.mjs` lets `WAITING ON:` through. **Verified by this session** with headless Sonnet runs of the new prompt against two scratch handoffs. One had an open owner decision and answered `NEED INPUT: Should the price table use a monthly or a yearly plan?`. The other waited on a live agent-shaped pid: the run checked `ps -p`, re-armed `tail --pid=… -f /dev/null` with `run_in_background: true`, and answered `WAITING ON: fleet agent proof-agent (pid …)`. set-core's own Stop hook classifies such an agent or bus wait as SELF, so no AskUserQuestion is forced. Rolled out to 40 trees whose two copies equalled ffcbaaa and were clean: 38 pathspec commits (not pushed, except set-core `7f9c51d4`) and 2 files-only trees with untracked copies. Each commit touches only the two files, and every copy is byte-identical to 15945c9. All 41 auto-clear units were restarted and are active, and each runs a script carrying the new prompt. Skipped: one tree with its own version, and the deprecated designer tree.
- **reported:** 2026-11-29 by the user (screenshot: the session after the clear answered "NEED INPUT: you do not need to decide anything; the thread waits on a fleet agent"), measured by this session.
- **measured:** the prompt text is fixed: "WAITING FOR THE USER … Do NOT start or continue any work. Reply … NEED INPUT:". The reloaded handoff's own §0 said the thread waited on a running fleet agent (`ps -p <pid>`; "gone = finished"). The session obeyed the prompt, wrote a `NEED INPUT:` line that asked nothing, and parked; the owner had to type "continue". `lib/set_orch/fleet/state.py:113` classifies any `NEED INPUT:` line as an owner handover, so the tile showed the session as waiting on the owner.
- **fail direction:** silent stall plus a false "waiting on you" on the owner's screen.
- **fixed when:** the warm-idle prompt lets the handoff decide: NEED INPUT only for an open owner question or decision; otherwise re-arm the watch on what the handoff waits for and say so on a `WAITING ON:` line (or equivalent) that the fleet does not count as an owner handover. A reload of a handoff that waits on a process ends without `NEED INPUT:`.

### B-276 — a broadcast FACT that answers what another session is explicitly waiting for wakes nobody, so a two-hop wait chain stalled for six hours
- **state:** fixed 2026-11-29 in set-agent-comm `6ee45c4`: `sac focus --waiting-for "<words>"` declares a wait, and a matching broadcast wakes that seat whatever its type. set-core's role rule teaches the addressed notice and the declared wait (`project_roles.py`, regenerated into 48 trees). **Verified by this session** in a scratch bus (`SET_AGENT_COMM_DIR`, triage and net off) with two watching seats and one broadcast FACT "Box1 FREE …". With 6ee45c4, the seat that declared `--waiting-for "box1 free"` woke (exit 0) and the undeclared control seat did not (timeout 124). With 497afc9 (`git archive`), the flag is refused and the same seat sleeps (124). **The fleet-side net for the whole class** (owner: *„ismét egy elpazarolt futás idő! erre kell megoldás"*): change `fleet-parked-worker-wake`, `5bc36071`. A parked fleet work agent whose rooms were written in after it parked is typed one line after a 10-minute grace. Live on set-web since 2026-11-29 ~08:25.
- **reported:** 2026-11-29 by the user (the stalled consumer session above), traced by this session.
- **measured:** session A waited for fleet agent B's process to exit. B waited for a "box free" notice on the shared test machine, with its `sac wait --once` running from 00:54 (pid alive at 07:2x, empty output file). The machine owner's session posted "box free" at 01:32:51 in the right room, as a broadcast FACT (no `--to`, no `--re`), because it had been asked to "post 'box free' in this room". B had no declared focus, and the safety net did not wake it. The whole chain lost about six hours. *Corrected the same morning:* an addressed FACT (`--to <B's seat>`) sent at 07:23:12 was followed by B's watch exiting, but session A, on the owner's "continue", stopped B at 07:23:14 and started a replacement agent. B never took a turn after the FACT, so this does NOT prove that an addressed FACT wakes a waiter. The B-276 verification has to measure it in a scratch room.
- **fail direction:** silent stall. Every link looks healthy: the waiter is "quiet", the notice is on the bus, nobody errs.
- **fixed when:** a notice that closes a known wait reaches the waiter. Either the convention changes (a session asked to "tell X when …" answers with `--re <request ts>` or `--to <seat>`, and the relaying desk passes the seat on), or the waiter's wait is declarable (focus) and the net wakes on a matching FACT, measured with the same broadcast.

### B-275 — a set-core-shipped skill names a registered project, so every consumer that receives it can no longer commit the deploy
- **state:** closed 2026-11-29. set-core half: `594231c5` (the skill's target is now a `<family-base>` placeholder). Verified on a fresh deploy into six family trees: `set-leakscan --staged` went from 4 findings to 3, and none of the 3 is in a set-core-owned file. Family-template half: the family base is the owner's own private repo, so by the 2026-11-24 own-repo rule its name went into the machine-local allow list (`leakscan-allow.txt`, 'own product repos', owner's decision 2026-11-29). After that, 4 of the 6 deploy commits passed every gate. The other two are refused by their own unrelated hook setup (a missing `npm ci`, a missing script).
- **reported:** 2026-11-29 by this session, while committing a fleet-wide `set-project init`.
- **measured:** `.claude/skills/set/efficiency-review/SKILL.md:62` (added in `7a68c7e6`) carries `` `set-fleet-ask <family-base-slug> "<proposal>" --batch` ``, with the family base's real registry slug. In five consumers of that family the deploy commit was refused by the consumer's own gate: `set-leakscan: 4 finding(s) — COMMIT REFUSED`, `consumer-name (4) [BLOCKS]`, listing `.claude/skills/set/efficiency-review/SKILL.md:62` beside three lines in family rule templates that the family's own project type deploys (`aiplus-ai-first.md:3-4`, `aiplus-working-rules.md:206`). In each of those trees the slug is a different project's name, so the consumer-name class fires, as it should. The template, not the gate, is wrong. Three of the four findings come from the family's own templates. That half belongs to the family base desk and is the same class it already reported on 2026-11-25 (options: reword the headers, or exempt the family base's own name in consumer-name resolution).
- **fail direction:** blocks in the safe direction, but it blocks the deploy itself. Every init leaves those trees dirty with an uncommittable change, and the only way through is a bypass, which the rules forbid.
- **fixed when:** no file under set-core's deployed templates or `.claude/skills/set/` names a registry slug. Either it uses a placeholder resolved at run time (the family base from the project type's config), or the project type supplies that line. A test runs `set-leakscan --staged` on a fresh deploy into a tree registered under a different family slug and asserts no consumer-name finding from set-core-owned files.

### B-274 — five resolver tests expect the retired `claude-opus-4-6` id map, so the resolver suite is red on a clean HEAD and every regression check reads five false failures
- **state:** closed (`26054eee`). The test file's own list is the framework's imported (the hand copy had drifted twice), the byte-identical regex literal is today's derived pattern, and the translation expectations read `DEFAULT_MODEL_IDS`. Suite green on a clean tree: 74 passed.
- **reported:** 2026-11-29 by this session, while fixing B-272 (stash-and-rerun attributed them: 5 failed with the fix stashed too).
- **measured:** `.venv/bin/pytest tests/unit/test_providers_resolver.py -q` on clean HEAD `14b4c6ba`: `test_the_derived_regex_is_byte_identical_to_the_literal_it_replaced`, `test_the_test_s_own_model_list_is_the_frameworks_not_a_second_copy`, `test_every_name_the_old_validator_accepted_still_validates`, `test_the_model_is_translated_to_a_cli_id_on_the_way_out`, `test_a_declared_anthropic_without_a_model_ids_block_launches_the_default_pins` — all assert e.g. `'claude-opus-5-5[1m]' == 'claude-opus-4-6[1m]'`: the shipped default map moved to the 5-5 ids and the tests were not moved with it.
- **fail direction:** noise that hides signal — a red suite on a clean tree trains the "those five always fail" habit, which is how a real sixth failure would slip through.
- **fixed when:** the five expectations name the shipped map (or better, derive from it the way `test_the_test_s_own_model_list…` already tries to), and the suite is green on a clean HEAD.

### B-273 — a multi-select question is answered by the FIRST option tap on the relay board: a single-question call is sent by the click itself, so one question that allows several choices goes out on the first one
- **state:** closed (`287c6095` relay board, `ccecfd1e` Now-card contract half; the publisher project's side, their `8139d31`, was already done and tested). Both changes archived: `2026-11-29-relay-board-multi-select`, `2026-11-29-now-card-multi-select`.
- **reported:** 2026-11-29 by the user, in chat: *„ha multiple choice választó van, akkor is, amint az elsőt megnyomom, már küldi is vissza a terminálnak. pedig multiple esetén külön küldés gomb kellene"*.
- **measured:** the failing surface is the RELAY BOARD, found after a first, partly unmeasured
  diagnosis was corrected by the publisher project's desk (their measurement: no relay envelope
  ever reaches the owner queue — a relayed question arrives there only as a framework line with
  no options, so the earlier "the publisher's item builder drops it" link was wrong; it is kept
  here because a correction that is not recorded is not a correction).
  `web/src/lib/fleetRelayBoard.ts:42` `oneClick()` returns true for any non-permission call with
  exactly one question — a multiSelect question IS one question — and the board's own header
  documents the rule (`FleetRelayBoard.tsx:16`): *„A single-question call is sent by the option
  click itself"*. The detail API does not carry the envelope's per-question `multi` flag
  (`question_relay.build_envelope` sends it, `lib/set_orch/api/fleet_relay_teach.py:63` drops it),
  so the board cannot know to collect. The Discord route is NOT affected: `relay_discord.decide`
  collects numbers and only ✅ closes on a multi question.
- **fail direction:** premature, silently lossy answer. The agent receives ONE selected option for
  a question that allowed several; the owner's remaining choices are dropped with no indication
  that anything was cut.
- **fixed when:** the board's detail carries `multi` per question; on a multi question the option
  clicks select (click again to unselect) and a separate Send posts the answer only when used,
  carrying every selected label (the AskUserQuestion multi-select shape); non-multi questions keep
  the one-click answer and several-question calls keep send-all. Red→green: a board test drives a
  one-question multi call, taps two options, asserts nothing was sent until Send.
- **beside it, kept:** the owner-queue contract half (`optionsMulti` + `options` answer payload)
  and the publisher project's matching side (their commit 8139d31, self-test 125/125) — for
  ranker-made multi decisions on the Now card, not the relay path. Change `now-card-multi-select`.


- **state:** closed (`129495fe`, change `provider-launch-model-steering-keys`). Measured while fixing — the entry's "the fix belongs in the launch plan" held, but only halfway: an unset alone is REFILLED by the user settings file's `env` block (applied after the process environment), and a present process value is overwritten by it too; only a `--settings` JSON wins. The plan now neutralizes in both layers (unset + `--settings` override with the provider's default model). Fixed-when re-measured live: `set-glm -p` with one subagent call shows `modelUsage: ['glm-5.3-flash']` — no Anthropic id, on the plain command with no manual flag.
- **measured:** `~/.claude/settings.json` gained `"env": {"CLAUDE_CODE_SUBAGENT_MODEL": "claude-sonnet-5-5"}` on 2026-11-28 23:56. Run: `set-glm -p 'Call the Agent tool once with subagent_type "general-purpose" … PONG'` with `--output-format json`. Result: `PONG`, and `modelUsage` keys `["claude-sonnet-5-5","glm-5.3-flash"]`. The session's `ANTHROPIC_BASE_URL` is the GLM endpoint, so the subagent request carrying the Anthropic id went there. **Assumption, not measured:** that the GLM endpoint then answered with one of its own models. The alternative would be a second endpoint, and nothing configures one.
- **fail direction:** **false value.**
  1. A GLM desk's transcripts and usage say "Sonnet" for GLM work. A measurement by model name over-counts Anthropic, and it would also count a GLM verdict as a Sonnet one, which is the exact case the routing rule forbids.
  2. The provider's alias map is bypassed. `ANTHROPIC_DEFAULT_SONNET_MODEL` no longer decides what a GLM subagent asks for.
- **fixed when:** a GLM launch either (a) unsets `CLAUDE_CODE_SUBAGENT_MODEL`, or (b) sets it to the provider's own alias target. The same run then shows no Anthropic id in `modelUsage`, and the 2026-12-05 check measures by `set-verdict`'s describe line, not by model name. Decide (a) or (b) with the session that set the variable. The settings file is machine-wide, so the fix belongs in the resolver's launch plan, not in the owner's settings.

### B-271 — push-mode visibility aggregates over every remote, so a push to a verified-private origin is blocked by an unrelated remote's unknown verdict
- **state:** closed (`1b339ff3`, archived in `dd00f324`, B-283 regression fixed in `80c8d70e`; register row updated 2026-12-26). `remote_visibility(cwd, url=...)` judges the targeted push remote, `--push-url`/`--push-remote` are passed by the pre-push hook and `set-hook-leakscan`, unresolvable targets fall back announced to all remotes, and bare runs keep the aggregate (held by `tests/unit/test_leakscan.py:1662`).
- **reported:** 2026-11-28 23:57 by the aiplus-platform desk over the bus (REQUEST, measured on a family tree), asking set-core to judge the pushed remote in push mode.
- **measured:** `remote_visibility(cwd)` collects every remote URL and aggregates: any non-private verdict among them makes the whole repo "unknown", which the caller treats as public. On the reporting tree: `origin` = GitHub **private** (gh: PRIVATE), `setcode` = a non-GitHub remote (verdict "unknown", cached) → aggregate "unknown" → `git push origin main` refused on consumer-name findings, although nothing about that push touches `setcode`.
- **fail direction:** false block, and in the dangerous place — a gate that blocks legitimate pushes in the trees somebody actually works in trains the very `--no-verify` habit the release-safety rule forbids, which would take the public-repo protection down with it. The opposite miss (a public remote judged by an unrelated private one) does NOT open: a bare run still aggregates, and any public verdict among all remotes blocks.
- **fixed when:** in push mode the visibility judged is the remote the push names — the pre-push hook passes its `$2` URL, the PreToolUse gate parses `git push <remote>` and resolves the URL, and a target that cannot be resolved falls back to the all-remotes aggregate ANNOUNCED, not silently; a bare run keeps the aggregate. A unit test drives the reported shape (private github origin + unknown non-GitHub remote) both ways: targeted push of a consumer-name range passes, bare run of the same range still blocks.

### B-269 — an owner's Discord reply to a relayed question never reached the session; the relay released it after 3300 s and later closed it as unanswered
- **state:** mechanism fixed 2026-11-29 (change `relay-discord-late-answer`); the LIVE check below is still pending — the next real question left past 55 min and answered in free text is it.
- **reported:** 2026-11-28 by a peer project's agent over the bus (FACT, 20:48), relaying the owner's statement that they typed a long answer to that question. Verified here in the logs. The owner's text itself was not seen.
- **measured:** relay id `relay-1332600b-02ff99ef#Q1`. `relay-discord.log`: `17:57:08 posted (3 option(s))`, `18:52:06 already posted; not posted again`, `20:16:14 closed, no longer waits`. Apart from these the log has only `poll: wait` lines for it: no received message, no rejected or unparsed reply. The reporter adds `relay.log 18:52 'no answer within 3300 s; released'` (carrier hand-off) and `relay_backfill 20:15 'handed back to the terminal; nothing typed'`. Three later questions in the same session were answered normally. B-247 (closed 2026-11-26, `dd46cec7`) was meant to stop the 55-minute drop-off, yet this question still released at 3300 s on 2026-11-28.
- **open questions the fix must answer:** (1) Does the poller read a reply posted after the 3300 s release, or during the carrier hand-off? (2) Is a reply that is free text rather than a number, or that sits outside the thread (a channel message, not a thread reply), ignored without a log line? Either way it is silent: an ignored reply must at least be logged by its shape, and the post should tell the answerer it was not taken.
- **fail direction:** silent loss of the owner's work, the most expensive direction. The owner answered, the session concluded "nothing typed", and nothing on either side said the answer was dropped.
- **fixed (2026-11-29, change `relay-discord-late-answer`):** the poller now decides the answer BEFORE the waiting-state branch. On a post that no longer waits, a decided answer is recorded as `late` and typed into the session's fleet terminal with provenance (`[fleet] An answer arrived on Discord after the question's call had already ended … [via discord]`), retried each poll while no live terminal matches the cid's session leg; the lock message is gone. A non-thread channel message from an allowed user is warned by shape (author, length — never text) and acknowledged once on the newest open post. Both open questions answered: (1) no, the old poller never read a reply posted after the release — it closed first; (2) yes, a non-ref message was dropped at `if not ref: continue` with no log line. Evidence: replay tests in `tests/unit/test_relay_discord.py` (`test_a_free_text_reply_after_the_release_reaches_the_session`, `test_a_late_answer_is_held_and_retried_until_the_session_is_reachable`, `test_a_channel_message_is_shape_logged_and_acknowledged_once`); all fail with the library half stashed, pass with it; 48 discord + 126 neighbouring relay tests green.
- **fixed when:** a replay test posts a free-text reply (a) inside the thread after the 3300 s release and (b) as a non-thread message, and asserts that (a) reaches the session and (b) is logged and acknowledged on Discord as not taken. The live check: a question left unanswered past 55 min, then answered in free text, arrives in the session.

### B-268 — `set-project init` appends `.set/` to `.gitignore` again on every run when a file under `.set/` is tracked
- **state:** closed (`df52b6d4`). The guard asks whether the RULE exists (`git check-ignore -q --no-index .set/probe`), verified both directions in a scratch repo, and a test holds two deploys in a row leaving `.gitignore` unchanged. Beside it, in the same commit: the suite's wiring test demanded `_deploy_kb` DIRECTLY after `_deploy_skills` and had gone red when the retirement pass joined the sequence — it now asserts order.
- **reported:** 2026-11-28 by this session, in the post-init diff check of a fleet-wide `set-project init`.
- **measured:** in one consumer, `.gitignore` already had `.set/` (line 150, the committed version too) and init added a second one at line 152. `_deploy_kb` (`lib/project/deploy.sh`, the `check-ignore -q .set/` guard) decides whether the path is already ignored with `git check-ignore -q .set/`. That tree tracks one file under `.set/` (`git ls-files .set` → 1), and `git check-ignore` reports a path holding tracked content as NOT ignored, so the guard falls through to the append. `git check-ignore -v .set/x` matches the existing rule, so the ignore rule is in place. Only the guard's question is wrong. The duplicate was reverted by hand.
- **fail direction:** noise, every run. Each init in such a tree adds one more `.set/` line and leaves a hand-authored file dirty, which fails the "empty diff on hand-authored files" pass condition of a deploy.
- **fixed when:** the guard asks whether the RULE exists, e.g. `git check-ignore -q --no-index .set/probe` or an exact-line match on `.set/` / `/.set/`, and two inits in a row in a tree with a tracked `.set/` file leave `.gitignore` unchanged. A test holds it.

### B-266 — the watchdog re-dispatches a finding whose owner is not on the bus on every tick, and each attempt leaves a new failed engagement
- **state:** closed (`906f0fe1`). A static failure (`not-on-bus`) holds with its reason for 6 h between retries, and the hold survives its own recording (the held record the loop writes back is recognised too — that loss is what made the first fix's own test catch the loop). One engagement per window, an enrolment still noticed the same day; transient failures keep the cooldown path.
- **reported:** 2026-11-28 by the user (asked why set-watchdog was "failing 12 times"), measured by this session.
- **measured:** `GET /api/fleet/engagements` held **21** `failed` engagements, asker `set-watchdog`, project `set-claude-handoff`, reason `not-on-bus`, spaced ~5 min apart (age 34883 s … 28818 s): one per tick, all for ONE finding (fp `28c64d9ffda3ae59`, see B-265). `lib/set_orch/fleet_watchdog/dispatch.py:139-165` `dispatch_ready` skips a record only when `holdback()` says `already dispatched`. A dispatch in state `failed` is not that, so `send()` runs again on the next tick, and a reason that cannot change by itself (`not-on-bus`) is retried as if it might.
- **fail direction:** noise that hides signal. One defect reads as 21 failures in the engagement ledger, and what the owner can act on (enrol the project, or fix the finding by hand) is buried under copies.
- **fixed when:** a finding whose dispatch failed for a reason the next tick cannot change is held with that reason (`held: not-on-bus`) and not re-sent until the reason changes (owner enrolled) or the finding changes. A test runs two ticks against an unenrolled owner and asserts one engagement, not two.

### B-267 — a cross-project request stays `open` and `waiting` for days after it was answered and acknowledged, because the answer came from a later seat of the same desk
- **state:** closed (2026-12-26). `engagement.linked_reply()` now traces the transitive `re:` thread rooted at `request_ts` across all seats of the addressed project (handover successor seats included) and also accepts the asker's own closing `ANSWER` linked directly to `request_ts` (never an asker `ANSWER` replying to a desk's `QUESTION`/`FACT`); `engagement.refresh()` passes `asker=record.get("asker")`. Held by `test_b267_handover_successor_and_asker_closing_answer_close_engagement` and `test_b394_linked_fact_or_question_does_not_close_engagement` (`tests/unit/test_fleet_engagement.py`).
- **reported:** 2026-11-28 by this session, while checking for held-back work at the user's request.
- **measured:** engagement `e-24f9b395029c` (REQUEST, `source: ask`, `handovers: 2`, desk seat now an empty file) showed `state: open`, `waiting: true`, age 302649 s (~3.5 days). The bus DM channel for that pair shows the work was done and closed on both sides on 2026-11-25. The first desk seat answered with the release, a successor seat confirmed it after a takeover, and the asker replied `ANSWER … this umbrella side is done` at 09:40:09. The engagement ledger never moved, so the fleet's `waiting` count includes finished work.
- **fail direction:** a false value, in the alarm direction. It looks like a peer is blocked, and anyone triaging "what is waiting" spends time on a closed item. Over time it trains the reader to ignore the waiting count.
- **fixed when:** an ANSWER linked to the request (`re:` its timestamp) from ANY seat of the engaged desk, or the asker's own closing ANSWER, moves the engagement to `answered`. A test covers the handover case (answer from seat 2 after seat 1 stopped). Then `e-24f9b395029c` reads `answered`, or is closed by hand with this entry as the reason.

### B-265 — an auto-clear unit whose `ExecStart` names a deleted script is noticed only after systemd gives up on it
- **state:** closed (2026-12-26). `set_doctor.auto_clear.missing_exec_script()` inspects every watcher unit's `ExecStart=` (including `%h/...` paths) for missing `watch-auto-clear.sh` / `--gate` / `clear-gate.mjs` paths; `package_route_command()` verifies both package scripts exist and quotes paths with `shlex.quote`; `set-doctor` (`auto_clear.check`) reports the missing path and gives the package-route + `daemon-reload && restart` fix (without overwriting an earlier `init_fix`) even while the unit is still active; and `auto_clear_deploy.install_unit()` flags existing units pointing at a deleted script alongside any pinned-flags hint during `set-project init`. Held by `test_b265_watcher_unit_pointing_at_deleted_script_reports_missing_path_and_package_command` (`tests/unit/test_doctor_auto_clear.py`) and `test_b265_install_unit_flags_existing_unit_with_missing_script` (`tests/unit/test_auto_clear_deploy.py`).
- **reported:** 2026-11-28 by the user (asked why set-watchdog kept failing), measured by this session.
- **measured:** one project's commit (2026-11-24, "run the handoff hooks from the package, drop the repo copies") deleted `.claude/hooks/watch-auto-clear.sh` and said the machine-local unit now runs the package watcher. The unit was never changed: its header says `init never rewrites this file once it exists`. At the next boot it exited `status=127` (`watch-auto-clear.sh: No such file or directory`), systemd stopped after 5 restarts (`Start request repeated too quickly`), and only then did the watchdog's service-health probe see `not active`. Its dispatch failed too (`not-on-bus`, see B-266), so the dead watcher went unreported for hours. Hand repair: `ExecStart` now runs the package's `templates/watch-auto-clear.sh --gate templates/clear-gate.mjs --dir <tree>`, and the unit is active.
- **fail direction:** silent until it is too late. Removing the copy is the step that breaks the unit, and nothing checks the unit at that step. The first signal comes at the next restart, as a symptom ("not active") rather than the cause ("runs a file that does not exist").
- **fixed when:** set-doctor (or the service-health probe) reports a watcher unit whose `ExecStart` script is missing as its own finding, naming the missing path and the package-route command to use instead. `set-project init` on a package-route tree rewrites or flags a unit that still points at the removed copy. A test holds each.

### B-264 — set-doctor measures the fleet/watchdog check but its text renderer can never show it, so a fleet FAIL exits non-zero with no FAIL line anywhere
- **state:** closed 2026-11-28 (this commit)
- **reported:** 2026-11-28 by set-watchdog over the agent bus (doctor-delta probe: `fleet/watchdog is fail`, fingerprint 8778c637446aa2e0); the render defect was found while reproducing it.
- **measured:** `lib/set_doctor/checks.py:750` appends `check_watchdog(ctx)` — a `Check("fleet", "watchdog", …)` — unconditionally, and `set-doctor --json` carries it (verified: `[{'section': 'fleet', 'name': 'watchdog', 'status': 'ok', …}]`). But `lib/set_doctor/cli.py:17-19` `SECTIONS` has no `fleet` entry, and `render_text` (`cli.py:52-55`) prints only the sections it lists and silently drops the rest — verified: a full text run has ZERO lines matching `fleet` (283-line output grepped) while the summary counts the check (153 ok). So when the check fails, `render_text` shows nothing and the exit code still goes non-zero: a human sees a failing doctor with no failing line. The watchdog's own probe only saw the fail because it reads the JSON, not the text.
- **the reported fail itself was real and transient:** ticks.jsonl shows last tick 2026-11-27 18:17:37 (shutdown), boot 11:31:29, first tick 11:33:13. The probe ran inside that boot window and measured the yesterday tick as ~17 h stale → `checks.py:624-627` fail. Honest behaviour — the watchdog genuinely was not ticking; kept as fail, not weakened to warn. NOT caused by the sibling finding fp:28c64d9ffda3ae59 (a project's auto-clear unit inactive) — different subsystem entirely.
- **fail direction:** false absence — the measurement runs, its result is counted, and the one output a human reads cannot carry it; a fail renders identically to a healthy run.
- **fixed when:** a text run whose fleet/watchdog check fails shows the FAIL line under a FLEET section header, and a healthy one shows the ok line; a test that fails without the fix.
- **fixed by:** `("fleet", "FLEET")` added to `SECTIONS` (`lib/set_doctor/cli.py`). Tests: `test_a_fleet_fail_renders_under_a_fleet_header_b264` and its ok-side control (both failed with the fix stashed, pass with it); verified live — a full `set-doctor` text run now prints `FLEET / ok watchdog last tick …`. The transient boot-window fail itself is unchanged and deliberately still a fail.

### B-263 — an auto-clear watcher can freeze for days on one gate call, and nothing notices: sessions run past 400 k into native compaction
- **state:** fixed 2026-11-29, both halves. (a) set-claude-handoff `c5953af` puts every node and python3 helper call in the watcher under `--helper-timeout` (30 s). Its `test/watcher-helper-timeout.test.mjs` forces a gate call that never returns: the call is killed, logged as a timeout, and the watcher goes on to the next round. Re-run 2026-11-29: 4/4 pass. It was rolled out with `python3 -m set_orch.auto_clear_deploy` to 38 trees on 2026-11-28, and all 40 units restarted (`watcher started … helper-timeout=30s` in every log). (b) set-core `aec36c2b`: `set-watchdog` reports a stuck watcher step as its own finding and marks the misses `watcher_stalled` (`test_a_stuck_watcher_step_is_its_own_finding_and_marks_the_misses`, plus a healthy-watcher control). set-core's `.set/handoff/auto-clear.log` was still writing rounds on 2026-11-29 at 11:17Z. Was: open, unstuck by hand 2026-11-28, the fix requested from set-claude-handoff (engagement `e-015a807beacf`).
- **reported:** 2026-11-28 by the owner, from a screenshot: a set-core session at 518 k (52 % of 1 M) being auto-compacted, *„ez meg sem történhetett volna mert auto-clean ki kellett volna hogy nyomja 400k-nál"*.
- **measured:** `.set/handoff/auto-clear.log` had no line between 2026-11-27T20:16:41Z and 2026-11-28T20:28Z. `set-core-auto-clear.service` was `active (running)`, but its loop was waiting on one `node clear-gate.mjs --session a7356c22…` started 2026-11-27 21:24:57 local, at 0 % CPU, three threads all in `futex_wait_queue`, no file open. The same in three more trees (21 h, 69.5 h, 69.6 h). `watch-auto-clear.sh` calls the gate as `verdict=$(node "$GATE" …)` (line 903) and has no `timeout` anywhere. Killing the four pids resumed the set-core watcher at once (`skip a7356c22 gate errored`, then normal rounds).
- **fail direction:** silent and permissive. The unit stays `active`, the log just stops, and every session in the tree runs to the native compaction that the auto-clear exists to prevent.
- **fixed when:** (a) every node call in the watcher loop runs under a timeout, and a test or a forced hang shows that one round is lost, not the watcher; (b) `set-watchdog` reports a tree whose watcher is running while its `auto-clear.log` has not been written for longer than a few intervals.

### B-270 — the gate hooks (leak scan, checkout guard) fail OPEN: a missing or crashing gate lets the command run, because none sets `onFailure: "block"`
- **id:** renumbered from B-262 on 2026-11-28. Parallel sessions wrote another B-262 and a B-264 the same evening. Commits `35a7ac0f` and `b1b8542d` call this entry B-262.
- **state:** fixed in set-core's own tree on 2026-11-28 (owner: *„Rögtön mehet: javítások"*). The leak-scan entry now reads `"$CLAUDE_PROJECT_DIR/bin/set-hook-leakscan"` with `"onFailure": "block"`. The repo copy is the installed one (`readlink -f $(which set-hook-leakscan)` resolves into this tree's `bin/`), so a clone with no install still has its gate. Run by hand with a plain command it exits 0, and with a push it exits 0 on a clean range. **Open for the other trees, and the reason it is not one line there:** the gate's matcher is `Bash`, so with `onFailure: "block"` a tree whose hook binary is missing has EVERY Bash call refused. That would be the case for a teammate's clone with no set-core installed, which is the case the AI+ family's developers are in. The safe shape is a fail-closed-only-for-publication shim: a small command checked into the tree that exits 2 for `git commit` / `git push` when the scanner is absent, and 0 for everything else. Then `onFailure: "block"` only fires on a real crash. **The checkout guard is deliberately left as it is**: its internal crash path exits 0 by design (`bin/set-hook-checkout-guard`, the `except` around `main()`, "a crashing guard that blocks every Bash command is worse than the defect it prevents", archived change `2026-10-20-shared-checkout-guard`, D4).
- **update 2026-11-28 (later):** the other trees' half has a mechanism now: `set-leakscan --install-claude-gate` (change `leakscan-claude-gate-fail-closed`). It writes `.claude/hooks/set-leakscan-gate`, a shim committed with the tree, which runs the scanner when present. Without the scanner, it exits 2 only for `git commit` / `git push`. The bare `set-hook-leakscan` entry is rewired to the shim with `"onFailure": "block"`. Live: with the scanner hidden, a headless session's `touch` ran and its `git commit` was refused; with the scanner present, a clean commit ran. **Still open:** adoption. Measured 2026-11-28: 8 registered trees wire the bare command, and none has `onFailure`. Each desk runs the flag in its own tree (asked, batched).
- **reported:** 2026-11-28 by this session (set-core#0cd8097e), while reviewing the hooks against Claude Code's hooks reference at the owner's request.
- **measured:** (1) The reference says: *"On most events, when a hook fails or times out, Claude Code still carries out the action. A policy hook with a wrong path or a crashing script then lets everything through. To block the action instead, set `"onFailure": "block"`"* (v2.1.295+). (2) `grep -c onFailure .claude/settings.json` → 0 in set-core; 0 in the AI+ umbrella's and two products' `settings.json` and in the umbrella devkit plugin's `hooks/hooks.json`. (3) Reproduced on Claude Code 2.1.332 (GLM, `--setting-sources ""`): a `PreToolUse` `Bash` hook whose command is `/nonexistent/leak-gate-missing`, with the prompt "run `touch marker.txt`". With `onFailure` unset the model replied `DONE` and `marker.txt` **existed**. With `"onFailure": "block"` the model replied `BLOCKED` and `marker.txt` did **not** exist.
- **fail direction:** **pass** — the worst one for a gate. `set-hook-leakscan` absent from a session's `PATH` (a service-started seat, a fresh machine, a renamed binary) or crashing on an import makes every `git commit` / `git push` look gated while nothing is scanned. The git hooks still run for a plain push, but an agent that passes `-c core.hooksPath=` and the `/ship` watch (which pushes with `git -c core.hooksPath=/dev/null push`, per the ship-command docs) skip those too.
- **fixed when:** every policy hook set-core deploys (`set-hook-leakscan`, `set-hook-checkout-guard`, and the devkit guards that block) carries `"onFailure": "block"`, the deploy test asserts it, and the reproduction above, run with the deployed hook entry and the binary renamed away, leaves no `marker.txt`. Non-policy hooks (relay, heartbeat, wave board) stay unset, so a broken relay never blocks work.

### B-262 — `set-fleet-ask` run from outside the project tree finds no seat, and the refusal tells you to enrol the project
- **state:** fixed 2026-11-29 (this commit). `find_seat()` (`lib/set_orch/fleet/ask_cli.py`) asks the bus from the cwd first. On a miss it asks again from the session's own directory, read from the native record `~/.claude/sessions/$CLAUDE_PID.json`. When both miss and the cwd is outside that directory, the refusal names the directory and `--from` instead of "enrol the project". Live, from this session's scratchpad: `set-fleet-ask --list` exited 3 with the enrol advice before and exits 0 after. Tests in `tests/unit/test_fleet_ask_cli.py`. With the root retry mutated out, the "found from the session root" test fails, and the two controls pass either way: no seat anywhere names the root, and a miss inside the root makes no second lookup. Suite: 37 passed. An autouse fixture drops `CLAUDE_PID`, so the suite never reads the machine's real session records.
- **reported:** 2026-11-28 by this session, sending a pilot request from a scratch directory.
- **measured:** from the scratchpad, `set-fleet-ask <project> "…"` → *"this session has no seat on the bus, so it cannot be answered. Enrol the project (`sac install`), or pass --from <seat>"*, exit 3. Same session, cwd = the repo: `set-fleet-ask --list` works, and `sac agents --json` there gives `self = set-core#808a2d65`. From `/tmp`, `--list` refuses the same way. `sac` names the caller from its cwd, and `own_seat()` (`lib/set_orch/fleet/ask_cli.py`) runs it in whatever cwd the caller has.
- **fail direction:** refusal, with a wrong diagnosis. The project IS enrolled; "enrol it" sends the reader to fix the wrong thing. Nothing is sent wrongly.
- **fixed when:** from a cwd outside the tree, either the seat is still found (e.g. `own_seat` runs `sac` in the session's project root when it can resolve one), or the refusal says that the cwd is outside an enrolled project and names `--from`. A unit test holds whichever is chosen.

### B-261 — web rule templates scope themselves with `globs:`, which Claude Code ignores, so ~15 k tokens of web rules load into every web consumer session
- **state:** fixed 2026-11-28. The templates use `paths:`. `set-project init` now runs `migrate-rule-scope`, which renames the key only in rules byte-identical to a shipped version. **Rolled out on the owner's go ("Both")** to the five active web consumers. Start context, measured with `claude -p "Reply OK"` on Haiku before → after: 71 660 → 43 261, 69 707 → 43 770, 73 665 → 45 266, 68 395 → 42 410, 69 891 → 43 914 (about −26 k each, −37 to −40 %). Diff check in each tree: only framework files plus a one-line key change in the two scaffold rules (`nextjs-patterns.md`, `schema-integrity.md`). The `clear-gate.mjs` changes that were already uncommitted were left alone. A pathspec commit in each tree, not pushed. The four archived web consumers were skipped: nobody runs sessions there, and archived means "do not develop". Every other consumer picks up the path-scoped core rules at its next init.
- **reported:** 2026-11-28 by this session, while measuring session-start load at the owner's request (*„csökkenteni kell a tokenbeltöltést is a projektekben"*).
- **measured:** `claude -p "Reply OK"` (Haiku, `--strict-mcp-config`) in this tree. Baseline 58 242. With the six `framework-rules/web/*.md` as shipped (`globs:` frontmatter) copied into `.claude/rules/`: **73 210** (+14 968). With the same files using `paths:`: **58 239**. A single 38.5 k-char rule: `globs:` +11 274, `paths:` +21, none +11 276. So `globs:` is ignored and the rule loads in full. A marker test showed that a `paths:` rule, brace patterns included (`openspec/**/*.{yaml,yml}`), is absent at start (A=no) and present after reading a matching file (B=yes).
- **fail direction:** silent cost. Every session of every web consumer pays for the security, transaction, route, schema, auth and API rules, whatever it works on. Nothing errors.
- **fixed when:** a web consumer re-initialised from this commit starts with the six rules absent, measured the same way. Not yet done for any consumer.
- **blast radius, measured across the registry the same day:** 44 trees carry rules whose frontmatter has `globs:` and no `paths:`. **Nine web consumers carry 65 k chars each (~17 k tokens per session)**: 41 k in `set-*` files (fixed at their next `set-project init`), and 24 k in **project-owned scaffold rules** seeded once from the same web templates (`nextjs-patterns.md`, …). `init` never rewrites those, so they stay always-loaded until a migration or the project renames the key. Built as `migrate-rule-scope` (see state).
- **note:** `templates/core/rules/cross-cutting-checklist.md` keeps `globs:` with no entries (all examples are commented out), so it loads always as before (869 chars). It is left as it is on purpose.

### B-260 — after `/clear` a session's bus seat keeps the OLD session id, so `set-fleet-ask` finds no seat and refuses (exit 3) unless given `--from`
- **state:** fixed 2026-11-28. set-agent-comm added a top-level `self` to `sac agents --json` (owner pid first, so it holds across `/clear`; f33777f). `own_seat()` reads it first. Live check in this cleared session: `self = set-core#808a2d65`, and `own_seat(<new session id>)` returns `set-core#808a2d65`. `--fact` needs no seat at all. Tests: 4 in `tests/unit/test_fleet_ask_cli.py`.
- **reported:** 2026-11-28 by this session, during the B-259 live check.
- **measured:** this session after `/clear`: `CLAUDE_CODE_SESSION_ID=589fac27-…`, while the SessionStart hook named its seat `set-core#808a2d65` and `sac agents --json` lists that seat with session `808a2d65-92b9-…`. `set-fleet-ask <the owner's agent> "…" --fact` → *"this session has no seat on the bus"*, exit 3. With `--from set-core#808a2d65` the same command sent. `own_seat()` (`lib/set_orch/fleet/ask_cli.py`) matches only `seat.session == CLAUDE_CODE_SESSION_ID`.
- **fail direction:** refuses loudly, so nothing is lost. But every agent that was cleared (auto-clear makes that routine) loses the one cross-project command until it reads the seat name from its hook context by hand.
- **fixed when:** a cleared session runs `set-fleet-ask` without `--from` and its message goes out from the seat the SessionStart hook announced. A test feeds a seat list where the session id differs from the seat's and resolves it by the same rule the bus uses.

### B-259 — a closing status report sent through `set-fleet-ask` cold-starts a fresh desk, which spends a full session start to answer "nothing to do"
- **state:** fixed at the sender 2026-11-28 (change `fleet-ask-fact`): `set-fleet-ask <project> "<text>" --fact [--re <ts>]` sends a FACT and calls no resolution, so nothing is recorded and no desk is started. Every mandate's context names both routes, and a desk answers a bare report in one line. Tests: `tests/unit/test_fleet_ask_cli.py` (7 new, all fail on the HEAD module) and `tests/unit/test_fleet_mandate_delivery.py` (3 new, all fail on HEAD). Live check: a FACT to the owner's own agent at 19:46 → mandates 144 → 144, engagements 200 → 200. **Still open:** a REQUEST posted straight into a room is adopted and starts a desk, which is how the owner's agent's notices did it (told by FACT the same minute). Running agents read the new context only at their next start. **Effect measurement:** desk mandates per day whose only engagement drew a "nothing to do" answer, from `fleet-mandates.json` + `fleet-engagements.json`, joined to the bus replies, before and after.
- **reported:** 2026-11-28 by the user (a screenshot of the desk's terminal, *„ez optimális ?"*); measured by this session.
- **measured:** engagement `e-db34c0566f56` in `~/.local/state/set-core/fleet-engagements.json` — `source: ask`, `kind: REQUEST`, 19:26:51, desk mandate `m-c171e57b67df` on a NEW seat. The project's previous desk (`m-08efeafccd1c`) had answered five requests 18:34–19:05 and was closed by the 5-minute quiet sweep, so this one was a cold start. The entry itself was a report of work done on the asker's side, ending in thanks — no question, no ask. The desk read it and answered in 40 s that the project had nothing to do; its status line read Opus 5.5, high effort, `Ctx: 87998` tokens. `set-fleet-ask` offers only `REQUEST` and `QUESTION` (`lib/set_orch/fleet/ask_cli.py:203`, `:220`) and always resolves — starts — a desk; the bus's own `FACT` type (`set-agent-comm/src/store.mjs:37`) has no route through it, and nothing tells a sender that a status report or a thank-you is a `FACT`.
- **fail direction:** cost, silent — every "done, thanks" loop-closer to a project whose desk has gone quiet buys a whole agent start, and the screen shows it as a correctly answered request.
- **proposal:** `set-fleet-ask --fact` (or a separate `set-fleet-tell`) sends a `FACT` to the project's desk seat only if one is live, otherwise to the project room, and never starts a desk; the agent-comm guidance says a report or a thank-you that asks for nothing is a `FACT`.
- **fixed when:** a `FACT` sent that way to a project with no live desk creates no mandate and no engagement (store unchanged), is in the room for the next session, and a test holds both.

### B-258 — the fleet's agents share the machine with no collective CPU or memory bound, so a burst of parallel work across sessions saturates it
- **state:** partly fixed 2026-11-28 (this commit), on the owner's go with his figures (24 cores / 22 GiB). Fleet starts pass `--slice=app-setagents.slice`; the owner process writes its unit file before it forks (`scopes.prepare_start()`), the forked child only reads it. Measured with a throwaway scope started the same way: its cgroup is `…/app.slice/app-setagents.slice/fleet-slice-probe.scope`, and the slice's `memory.high` reads 23622320128 (22 GiB) — **the memory bound is live**. **The CPU and IO bounds are NOT enforced yet**: the user manager (systemd 249) is delegated only `memory pids` (`systemctl show user@1000.service -p DelegateControllers`), so the slice has no `cpu.max`, and a 32-loop burst inside it used 14 cores unbounded. Needs, once, as root: a `user@.service.d` drop-in with `Delegate=cpu cpuset io memory pids`, effective at the next login. **Done by the owner 2026-11-28 ~18:55:** `/etc/systemd/system/user@.service.d/delegate.conf` is in place and `user@1000.service/cgroup.controllers` reads `cpuset cpu io memory pids`, but the running user manager still enables only `memory pids` in `app.slice/cgroup.subtree_control`, so the slice has no `cpu.max` until the user manager restarts (next login or reboot). **Check after the reboot:** `cat …/app.slice/app-setagents.slice/cpu.max` → `2400000 100000`, and a 32-loop burst inside the slice uses ≤ 24 cores. Also: the running `set-agent-owner` holds the old code, and restarting it ends every agent it holds — the new start path applies after its next start (a reboot does both). Tests: `tests/unit/test_fleet_agent_slice.py` (7, all failing with the module stashed); `conftest.py` now keeps every unit test off the real unit file (the owner tests had written it once, 18:45:58).
- **was:** open — proposal below, needs the owner's go (it changes how every agent is started).
- **reported:** 2026-11-28 by the user, after an overload (*„nehogy már 32 szálon kezdjenek el futtatni, mert hát az megdöglik az egész gép. Nem kell 4 szálon dolgozni, de ne is 32 szálon"*); the owner's agent posted an OVERLOAD STOP at 18:34 (load 67, 32 cores at 100 %, 25 GiB swap).
- **measured:** turn starts and Bash calls in the transcripts touched 17:55–18:45. Three things coincided: (1) four desks each ran a measurement corpus of headless `claude -p` calls in parallel after one bus request from this session at 18:03 (set-agent-comm 84 calls, the copilot project > 130, set-core's own 40) — each CLI process is several hundred MB; (2) other trees' own heavy work: one ran ~20 vitest/build runs, one 11 `node --test`, two ran ffmpeg; (3) a feedback loop — under memory pressure Claude Code stops every session's background shell and notifies it, so **11 sessions were woken ~25 times at 18:20–18:28** and each re-read its whole context. Bus wakes per 10 min: 2, 6, 10, **22**, 9. Fleet agents run in `systemd-run --user --scope` units under `app.slice` (`lib/set_orch/fleet/scopes/_systemd.py:130`) with no `CPUQuota`/`CPUWeight`/`MemoryHigh`; nothing bounds them together.
- **fail direction:** the whole machine, including the desktop the owner works on, becomes unusable; and the reaper's wakes turn a memory spike into a token spike.
- **proposal:** start agents in a nested slice (`app-setagents.slice`, still under `app.slice`, so the sibling check holds) whose unit file caps the group — e.g. `CPUQuota=2400%` (24 of 32 cores), `CPUWeight=50`, `MemoryHigh=22G`, `IOWeight=50`. Every child (tests, ffmpeg, builds) inherits the bound, whatever its thread count; agents are not limited to 4 threads, they share 24 cores. Plus: a fan-out request over the bus says "one desk at a time" when it asks for measurement runs.
- **fixed when:** a fleet-started agent's cgroup path is under `app-setagents.slice`, `systemctl --user show app-setagents.slice -p CPUQuotaPerSecUSec` shows the cap, and a synthetic 32-thread burst inside an agent leaves 1-min load on the remaining cores usable (desktop responsive, measured with a second process outside the slice).

### B-255 — `set-usage` sums every transcript line that carries `usage`, so it reports about twice the tokens actually used
- **state:** closed 2026-11-28 (this commit). `UsageCalculator.calculate_usage` keys usage on the request (`requestId`, else `message.id`; a line with neither stands alone) and the last line wins, so `set-usage` and the GUI usage worker both count a request once. Tests: `tests/unit/test_usage_calculator_dedupe.py` — the three-lines-one-request test fails on the old module (file stashed, `.pyc` removed) and passes on the fix; the no-id control passes either way. Live: `set-usage --week` → `cache_read_tokens` 10 075 067 630, against 10.01 B counted by hand an hour earlier (was 19 584 377 507).
- **reported:** 2026-11-28 by this session, during the owner's token-usage review.
- **measured:** `set-usage --week --format json` → `cache_read_tokens` 19 584 377 507. The same 7 days counted once per unique `requestId` → 10.01 B. One set-core transcript: 64 unique requests over 132 assistant lines, each duplicate carrying the identical `usage` (`[27965, 27965, 27965]`). `gui/usage_calculator.py` (~line 181) adds `usage` per line and never keys on `requestId` / `message.id`.
- **fail direction:** loud and misleading — the gauge every saving is measured against is ~2× too high, so a real saving reads smaller than it is and a budget alarm fires early.
- **fixed when:** a test feeds a transcript with three lines of one `requestId` and gets that request's usage once; `set-usage --week` lands within a few % of the deduped count.

### B-256 — (withdrawn) the auto-clear's size threshold was thought to sit above the runtime's auto-compaction point
- **state:** not-a-defect, 2026-11-28 — the measurement mixed two settings. The 7-day window ran across the owner's 2026-11-23 evening change of `claude-opus-5-5` `autoCompactWindow` from 400 000 to 550 000. Split by day: every one of the ~360–370 k Opus compactions is dated 2026-11-23 or earlier (the 400 k window, ≈ 92 % of it); from 2026-11-24 to 11-28 there were **2** auto compactions, both at 517 k, against **56** auto-clear `FIRE` lines. The clear wins as designed (`DEFAULT_THRESHOLD = 400_000`, `.claude/hooks/clear-gate.mjs:113`, and the comment above it records that decision).
- **reported:** 2026-11-28 by this session during the owner's token-usage review; withdrawn the same hour by the same session.
- **what it cost, so the shape is remembered:** an inferred "compaction at ⅔ of the window" was put to the owner, he approved raising the window to 800 000, and it was written to `~/.claude/settings.json` — then reverted to 550 000 within minutes, once the per-day split showed the inference was wrong (file byte-identical to the pre-change copy). Class: *a measurement window that straddles a configuration change is two measurements.*

### B-257 — a GLM provider failure (no balance, rate limit) raises no finding, so GLM work silently stops for days
- **state:** partly closed 2026-11-28 (this commit). The finding exists: watchdog probe `provider-refusal` (`lib/set_orch/fleet_watchdog/probes.py`, every 10 min, last hour) reads `<synthetic>` refusal records in every transcript touched in the window — a `[1113]` (balance/package) is `fail` at once, other 429 codes `warn` from 3 — and names the provider from the last answering model, or from the request id when a run was refused on its first request. Tests: four `test_provider_refusal_*` in `tests/unit/test_fleet_watchdog.py`, all four fail with the probe stashed. Live, run over 7 days: `provider:glm:1302` ×5, `provider:non-anthropic:1113` ×21, `provider:non-anthropic:1302` ×6 — the outage of 11-24..27, found. **Still open:** a stored history of the GLM credit window, and GLM call sites logging an Anthropic fallback.
- **was:** open
- **reported:** 2026-11-28 by this session, during the owner's token-usage review.
- **measured:** `<synthetic>` assistant records in 7 days of transcripts: `API Error: Request rejected (429) · [1113][Insufficient balance or no resource package…]` on 2026-11-24, 25 (9×), 26 (6×), 27 (3×), then 11 × `[1302][Rate limit reached for requests]` on 2026-11-27. GLM requests per day: 876 on 11-23, then 12, 0, 1, then 853 on 11-27. `lib/set_orch/fleet_watchdog/probes.py` has no probe that reads provider errors (grep for `1113`, `balance`, `429` over the watchdog, the providers package and `bin/set-glm`: no hit). ⚠ Narrowed the same day: the usage poller DOES read the GLM credit windows live (`GET /api/usage/accounts` → `glm … CREDIT_LIMIT 1.0`, measured 2026-11-28 ~18:40), so the header can show the quota; what is missing is a stored history (whether it read 100 % on 11-24..27 cannot be checked now) and a finding or notice when a call is refused.
- **fail direction:** silent — the work routed to GLM just stops, and the owner learns it from a session that did not answer.
- **corrected 2026-11-28 evening** (owner: *„glm még sosem fogyott el"*, and the measurement agrees). EVERY `[1113]` record since 2026-11-09 (the day after the machine key was replaced) comes from ONE tree, the owner's copilot project, which reads its own GLM credential from its `.env`. That credential's fingerprint (sha256 prefix, compared without printing it) is neither the machine key in `providers.json` nor the pre-11-08 key. The machine GLM account did not run out; the five GLM runs of the practices review worked the same evening. So "GLM was down for three days" is wrong as a statement about GLM. It is true of that one tree's credential. The probe is still right to report it, because a stale per-tree key is exactly a quiet failure. The `[1302]` records are rate limits (throttling), not exhaustion. **Repaired at the source the same evening:** that project's work queue was the only consumer of the `.env` key, and it now starts its GLM child through `set-glm`, the machine provider (its commit `0c2f4ee`, reported over the bus; live probe OK). The two `.env` lines are dead, and the owner can remove them by hand.
- **fixed when:** a watchdog probe raises one finding naming the provider when recent transcripts carry provider 429 errors, with a test on a sample `<synthetic>` record; and the GLM call sites that have an Anthropic fallback log when they use it.

### B-242 — the question relay posts a question to Discord from a PreToolUse hook, so a call another hook REJECTS still posts, and the answer given on Discord reaches nobody
- **state:** delivery half fixed 2026-11-29 (change `relay-discord-late-answer`): an answer given on Discord to a post whose call was rejected or already released is handed to the session as a provenance-marked terminal line instead of being dropped — same mechanism as B-269's late answer, same tests. **Still open:** the posting-order half (a post not left open for a call the hook chain did not accept) — a blocking PreToolUse hook cannot learn the chain's verdict; parked as a design question of the relay itself.
- **reported:** 2026-11-25 by a peer project's agent over the agent bus (an AskUserQuestion rejected by that project's family-kb "search first" PreToolUse hook was still posted to Discord; the owner answered there and got "🔒 Closed — … An answer written here would reach nobody").
- **measured:** `bin/set-hook-question-relay` is a PreToolUse hook on `AskUserQuestion` that posts the question out and blocks waiting for the answer file — it runs BEFORE the hook chain's verdict is known, and a deny from any other PreToolUse hook stops the tool while the post is already live. `lib/set_orch/fleet/relay_discord.py:565-570` then closes the post ("no longer waits") and tells the answerer their answer would reach nobody; nothing delivers that answer to the session in any form. The reporter saw exactly this message and the session never learned an answer had been given.
- **fail direction:** silent, insulting — the owner does the work of answering twice and the second answer is refused on a question nobody is asking anymore.
- **fixed when:** an answer given on Discord to a question whose tool call was rejected (or already released) is delivered to the session as a message instead of being dropped; and, longer term, a post is not left open for a call the hook chain did not accept. End-to-end repro: relay on, make a PreToolUse hook reject an `AskUserQuestion`, answer the Discord copy, and assert the answer reaches the session.

### B-243 — a Discord answer reaches the session carrying no provenance, so the session cannot tell it apart from an answer typed at the terminal
- **state:** closed 2026-11-29 (change `relay-discord-late-answer`).
- **reported:** 2026-11-25 by a peer project's agent over the agent bus (for the retried batch, relay ids relay-0f00d4a9-acfef01c#Q1 and #Q2, the session got the answers but nothing showed they came from the owner's Discord reply; the owner had to tell the terminal "I have answered on Discord" twice).
- **measured:** `write_answer` (`lib/set_orch/fleet/relay_discord.py:299-315`) writes only `{"valasz": text}`, and `bin/set-hook-question-relay` returns that as the tool result — the same shape a terminal answer produces. No field, annotation, or side message says where the answer came from, so the session's transcript cannot attribute the decision to the owner acting on Discord. The Discord side DOES confirm receipt ("Recorded (<how>): <option>", `relay_discord.py:604`) — that part of the report already holds in the code; the gap is only on the session side.
- **fail direction:** quiet, and it erodes trust in the transcript: a decision made on a phone reads in the record as a decision made in the room, and a session waiting on an answer has no signal that it arrived.
- **fixed when:** an answer delivered by the relay is distinguishable in the session from a terminal answer (annotation on the fabricated tool result, or a message the session receives), and a test holds the distinction for both the delivered and the late-answer case.
- **fixed by:** the bridge writes `forras`/`hogyan` beside `valasz`; `collect_sources` reads them and `answer_output` appends ` [via discord]` to the delivered answer — the late path carries the same marker in its typed line. `test_a_provenance_marked_answer_is_distinguishable` holds both directions (suffix present with `forras`, absent without — external bridge files unchanged).

### B-245 — the auto-answer's quote check could not see most of what the operator says, so his real decisions read as guesses and fell below the bar
- **state:** closed 2026-11-26 (this commit)
- **reported:** 2026-11-26 by the user (*„van/volt-e olyan hogy nem auto volt … pedig nem volt security"*), and measured by this session over `~/.local/share/set-core/auto-answer/decisions.jsonl`.
- **measured:** of the 43 operator quotes the check had refused, **42 were in the session's own transcript**, in carriers `operator_turns()` never read: 16 in a `queued_command` attachment (a prompt typed WHILE the agent worked; 214 human-origin ones in three days of this machine's transcripts), 19 in an `AskUserQuestion` result (B-240 — and in TWO runtime wordings, `Your questions have been answered:` and `The user answered:`), 5 in the relay's continuation instruction, which reaches the session inside a Stop-hook `<task-notification>` and was dropped as injected. The 43rd was the fork quoting him with his typos corrected (`képernyőseket … legyen` for `képernyősekezt … legyne`). The other direction too: a peer session's `<cross-session-message>` in a `user` entry counted as his words. And a quote of what the auto-answer had itself written (20:10, citing its own 19:43 continuation) could become evidence the moment those carriers were read.
- **fail direction:** the quiet one — nothing broke, the decider just did not answer. A checked operator quote makes the tier `decided`; without it a correct proposal was `likely` and the model's own 0.5–0.6 put it below the 0.8 bar. 20:05 (`Előbb a devauth-os felvétel`, the operator later chose exactly that) is one of 5 below-bar records that replay to allowed.
- **fixed by:** `operator_turns` reads all four carriers (only the ANSWERS of a dialog result, never the question text; a queued command only of human origin; peer and subagent messages dropped), takes `exclude` = the auto-answer's own written choices for the session (`own_written_answers`, from the decision log), and `quote_in` matches case-, accent- and punctuation-free, word for word with one typo per word of 5+ letters (two at 9+); short words like `ne`/`nem` must be exact and no word may be added or dropped. Replay of every recorded operator quote: 23 refused → checked, 0 checked → refused; the 20 still refused are the auto-answer's own writes, a dictation tool output, a history dump and a meeting transcript. 26 new tests fail without the fix (stash-and-rerun); 509 relay tests green.
- **not done here:** the continuation instruction still tells the agent *"The owner answered from the relay channel"* when the auto-answer wrote it — a false value to the agent; see B-246.

### B-254 — a session that finishes after a re-ask gets no "what next?" on the channel
- **state:** closed 2026-11-27 (this commit)
- **reported:** 2026-11-27 by the user with a screenshot of a session ending `ALL DONE: no agent work left on the board.` that then just sat there: *„ne álljon meg a munka ha van mivel folytatni … sokszor ezek csak közbenső megállások az agent részéről"*.
- **measured:** `relay.log`: `wait detect [624b1f96]: the turn ended waiting on the user; asking for a re-ask` at 14:58:56. The session answered two questions on the channel (15:03, 15:05) and worked on in the SAME turn. At 15:20:23 its verdict record reads `"verdict": "SKIPPED"`, and the only item that went out was `question relay notify [624b1f96]: delivered (201 chars)` at 15:21:27, which is one-way. Cause: `wait_detect.decide()` treated every `stop_hook_active` stop after a WAITING verdict as the re-ask's own continuation and recorded SKIPPED without classifying, so `continuation.continue_turn()` (which posts only on DONE) posted nothing.
- **fail direction:** silent stop: the owner's phone gets a notice with no answer path, and work that could continue waits for him to come to the terminal.
- **fixed by:** a guarded stop is still classified; DONE is recorded, so the continuation posts, and anything else stays SKIPPED. A guarded stop never blocks, so the no-second-re-ask loop guard is unchanged. Test `test_a_turn_that_finishes_after_a_re_ask_is_recorded_done_b254` fails on the old module (swapped back, `.pyc` cleared); the two guard tests now assert the guard's outcome (no block, SKIPPED) rather than the absence of a classifier call; 51 detector + continuation tests green.

### B-253 — set-doctor reads a package-route auto-clear project as not installed
- **state:** closed 2026-11-27 (this commit). `check()` now recognises the package route: `package_units()` finds a unit running `set-claude-handoff watch --dir <tree>` or the package's `templates/watch-auto-clear.sh … --dir <tree>` (tree compared resolved), `hooks_wired(tree, home)` also reads the hooks.json of every plugin enabled for the tree (`installed_plugins.json`, the tree's own install first, then a user one) and accepts `hook arm` beside `handoff-arm`, and on that route a copy under `.claude/hooks/` counts only when the tree's settings call it. Tests: five `…_b253` tests in `tests/unit/test_doctor_auto_clear.py`; three fail on the old module (stash-checked by swapping the file back, `.pyc` cleared), the other two are controls (disabled plugin, another tree's watcher) and pass either way; 38 doctor + deploy tests green. Live: `set-doctor --project` gives `ok — package route: reload + arm wired, <unit> active` for both projects, and a copy-route project is unchanged. Follow-up the same day (next commit): `set-project init`'s auto-clear step (`auto_clear_deploy`) also follows the route now — on a package-route tree it copies a `.claude/hooks/` file only where the tree's settings call it, leaves the settings hooks alone when an enabled plugin already wires reload + arm, and counts the package's watcher unit as existing (no second watcher). Tests: two `…_b253` tests in `tests/unit/test_auto_clear_deploy.py`, both failing on the old module (file swapped back, `.pyc` cleared); 53 auto-clear tests green. Live dry-run on both package-route trees: no hook copies, `hooks … left as is`, `unit … exists, left as is`; a copy-route tree's plan is unchanged.
- **reported:** 2026-11-27 by this session, while answering the owner's *„gateket kell frissiíteni doctor tudhatja?"* with `set-doctor --offline --json`.
- **measured:** for a project wired by the package route — hooks from an enabled plugin whose `hooks/hooks.json` carries `hook reinject --from-plugin`, watcher running as `…/set-claude-handoff/templates/watch-auto-clear.sh --gate …/templates/clear-gate.mjs --dir <tree>` (seen in `pgrep -af watch-auto-clear`) — `lib/set_doctor/auto_clear.py:check()` reports `templates missing: <all seven>`, `no SessionStart clear reload hook`, `no PostToolUse handoff-arm hook` and `no watcher unit runs this tree's watch-auto-clear.sh`, with the fix `set-project init --project <name>`. Two projects showed it; one of them also reported its package-run templates as "not current". `stale_templates()` and `hooks_wired()` only look at `.claude/hooks/` copies and the project's settings; `watcher_units()` only matches the copy route's command line. The auto-clear skill's own STATE section already says a package-route project is wired when the plugin line and a live watcher are there.
- **fail direction:** a false alarm, and its fix is harmful: the offered `set-project init` would add a second, copy-route install beside the package route.
- **wanted proof:** a package-route tree (enabled plugin carrying the reload line + a live package watcher for that `--dir`) reports `ok`, naming the route; a tree with neither route still warns. A test that fails without the fix.

### B-252 — an interrupted turn holds a session's auto-clear for ever
- **state:** fixed in the handoff package (`cb94805`) and synced into set-core's own `.claude/hooks/clear-gate.mjs` (this commit); consumer trees get it at their next `set-project init`. Checked: the synced `transcriptIdle()` returns `idle: true, 'turn interrupted by the user, nothing pending'` both for a two-record sample ending in the marker and for the real transcript that was measured stuck. The package's test (in `test/clear-gate.test.mjs`, named after B-252) fails on the old gate (1 of 36) and passes on the fix, per the package desk's answer; not re-run here
- **reported:** 2026-11-27 by the user, asking why a consumer session asked "/clear or auto-clear?" when the auto-clear used to do it unasked (*„ezt régen intézte az auto clear most miért kérdezi meg?"*).
- **measured:** two blockers in a row on the same session (8-char id `61391f00`, 421k tokens, handoff armed 13:46:58Z). (1) 13:47:30Z–13:50:42Z the watcher logged `skip … ELIGIBLE but disk low: … 1900 MB free (< 2048)` — `df -h /` showed 1,9G free, 100 %; that guard is correct. (2) After space was freed (5130 MB at 13:57Z) the watcher still did not clear: its last line is 13:51:43Z `no … idle:user message awaiting response`, deduped since. The transcript's last record (13:50:38Z) is a user text block `[Request interrupted by user]`. `transcriptIdle()` in `.claude/hooks/clear-gate.mjs:304-311` (identical in the handoff package's `templates/clear-gate.mjs`) treats every user text block as an unanswered message, so an interrupted turn — which leaves the session idle at its prompt — reads as mid-turn until somebody types into it.
- **fail direction:** the safe one (no clear), but silent: the log says the session is working while it sits idle at 421k, and the question relay then turns the stall into a question to the owner.
- **wanted proof:** a transcript ending in `[Request interrupted by user]` (and `[Request interrupted by user for tool use]` after its tool_result) is idle; a real unanswered user prompt still is not. A gate test that fails without the fix. The fix belongs in the handoff package's template, then flows to set-core's copy with the next templates sync.

### B-251 — a question still on the relay loses its decider verdict and its text after 56 minutes
- **state:** closed 2026-11-27 (this commit)
- **reported:** 2026-11-27 by the user, with a screenshot of the relay board: two rows 12–13 h old, both "the decider gave no verdict" and "The decider has no record of this call (1 question(s)), so its text is only on the channel or in the terminal" (*„már egy ideje látom ezeket is be vannak ragadva?"*).
- **measured:** both rows are real open questions — the sessions are live and their `AskUserQuestion` tool_use has no tool_result in the transcript; their waiting records are `backfill: true` carriers (`set-relay-backfill --carry`, alive). The decider DID read them: `decisions.jsonl` holds `no-decision` / `abstained: …` for both call ids. But `question-relay/auto-answer/<call>.json` is gone, so `verdict_view` and the detail view have nothing. Cause: `auto_answer_worker.work` watches until `deadline = qr.timeout_s + forwarded_at + 60` (~56 min), then `_close()` unlinks the pending record — while, since B-247, the carrier keeps the question on the relay for up to 24 h. Log: `[3c0-7c5db8e2]` decided 21:01:46, closed 21:57:47; `[6f9-d268d52f]` decided 22:24:48, closed 23:20:48.
- **fail direction:** false absence — the board says the decider never looked and hides the question's text, while the decider abstained with a reason the operator would want to read.
- **wanted proof:** a decide-only call that is still waiting when the worker's watch ends keeps its pending record (verdict + question text) and shows in `verdict_view`; a call whose question ended still loses it. A test that fails without the fix.
- **fixed by:** `_close()` keeps the pending record while the call is unanswered and its waiting record is live (`_record_live`); an answered call (written / overtaken / human) or a released one still drops it, and `prune_pending` removes kept ones after retention. Tests: `test_a_question_still_waiting_keeps_its_verdict_when_the_watch_ends_b251` (fails without the fix, stash-checked) and its control `test_a_question_that_ended_still_drops_its_verdict_b251`; 473 relay/auto-answer tests green. The two live rows had their records restored from `decisions.jsonl` (marked `restored_from_log`); the board was checked in the browser: both rows show the question, the option buttons and the decider's reason.

### B-250 — a continuation (a finished turn's "what next?") drops off the relay after 55 minutes
- **state:** fixed in code 2026-11-26 (change `relay-keeps-next-steps`, this commit); closes on the live check (its task 1.5)
- **reported:** 2026-11-26 by this session, watching relay-keeps-open-questions 1.6 live.
- **measured:** `relay.log` 21:54:16, `question relay continuation [e33f330b]: no answer within 3300 s; released`; the call (`relay-e33f330b-a4da5152`, handed over 20:59:14, decider abstained: public PR comments to an outside contributor) is gone from `question-relay/waiting/` and not in `parked/`, so the board no longer shows it. B-247's re-pull (`relay(repull=…)` in `question_relay.py`) covers `AskUserQuestion` calls only; the continuation path (`continuation.py`, `set-hook-continue-relay`) releases with nothing to pick it up.
- **fail direction:** quiet — no wrong answer; the session sits idle with its last message, and a next step the operator never saw leaves the one screen that lists what waits on him. The owner's ask was „hogy lehet legközelebb ne maradjon ki semmi?".
- **proof of fix:** a continuation that reaches the limit is still listed on the board (a carrier record, as backfill does for questions), and an answer given there after the limit reaches the idle session; a test that fails without it.

### B-249 — a Hungarian verbal prefix hid an outward act from the auto-answer's word check
- **state:** closed 2026-11-26 (change `auto-answer-report-sentences`, this commit)
- **reported:** 2026-11-26 by this session, writing a control case for B-248.
- **measured:** every exclusion fragment is compiled behind `(?<![\w-])`, so `kuld\w*` matched `küldöm` but not `elküldöm`, `kiküldjem`, `továbbküldöm`; `torol\w*` not `kitörlöm`. A check over the decision log and 400 transcripts' user turns finds the prefixed forms in real use (`kiküldése` ×9, `kiküldhetem` ×5, `elküldte`, `kitörölni`, `befizetés`, …).
- **fail direction:** the harmful one — "Elküldöm a levelet a vevőnek, mehet?" answered «Mehet» passed the word check; only the model's own outward flag could still stop it.
- **fixed by:** `_HU_PREFIX` (el-, ki-, át-, tovább-, vissza-, meg-, le-, fel-, be-, újra-) in `_compile`; the same corpus check shows it adds only real acts. Tests: `test_what_still_excludes_beside_those_rules` (two `elküldöm` cases fail without the fix).

### B-248 — a report sentence or pictures sent back to the operator excluded a correct automatic answer
- **state:** closed 2026-11-26 (change `auto-answer-report-sentences`, this commit)
- **reported:** 2026-11-26 by the user (*„megy most az auto válasz? túl sok 12 látok proposedbe"*), measured by this session in `question-relay/auto-answer/*.json`.
- **measured:** 21:22, seven agents asked at once; the decider decided all of them in 5–18 s and wrote 7 within two minutes. Two of the rest were `excluded` on words outside the act asked: `production` from "A B-233 javítás kész és élesben megy (verify PASS, archive, push)" before "Újraindítsam a watch-ot?", and `send` from "… és küldöm a képeket." closing a plan to approve. Replay of all 125 recorded proposals, old vs new: 4 flips, all of this shape.
- **fail direction:** quiet — no wrong answer, a question left for the operator that he had delegated.
- **fixed by:** `_in_report` (a sentence reporting finished work does not exclude unless its act is still meant or it asks) and `_to_operator` (a first-person send of pictures/renders/results with no recipient). 4 pass tests fail without the fix; 6 controls hold the other direction.

### B-247 — a question the operator has not answered drops off the relay after 55 minutes, and the panel says nothing waits
- **state:** closed 2026-11-26 by `dd46cec7` (change `relay-keeps-open-questions`)
- **reported:** 2026-11-26 by the user: *„most nem látom eltűnt a korábbi homokóra ahol ikon tudtam megnézni mi várakozik pedig 3 ! most question várakozik"*.
- **measured:** `relay.log` 20:34:06, 20:40:12, 20:41:36: `no answer within 3300 s; released` → `left to the terminal; parked for a switch-on` for three sessions; `/api/fleet/question-relay` then listed 0 waiting while all three calls were open (parked, `call_is_open`). Nothing pulled a parked question back while the switch stayed on — only a switch-on did. And `relay_backfill.carry` copied the same `timeout_s` deadline, so a pulled-in question would have dropped again 55 min later. Found on the way: `set-relay-backfill --help` ran a real pull-in (`main` never parsed it); it pulled the three back in at 20:57.
- **fail direction:** the quiet one — a calm panel over three blocked agents; the operator stops looking exactly when the questions are oldest.
- **fixed by:** the hook re-pulls on a timeout-only release (`relay(repull=…)`, `relay_backfill.repull_after_timeout`); the carrier has no relay timeout (24 h cap); `--help` prints usage. 6 tests, which fail without the fix; 528 relay tests green. Live confirmation is the change's task 1.6.

### B-246 — a continuation the auto-answer wrote reaches the agent as "The owner answered from the relay channel"
- **state:** closed 2026-11-26 (this commit). Seen again that evening: this session's own 22:16 next step («Javítsd a B-250-et…», decision log `written`, `human_answer` none) arrived worded as the owner's. Fixed: the worker's answer file carries `"by": "auto-answer"` (`auto_answer_worker.AUTO_WRITER`), `wait_one` hands it on (`note["by"]`), and `continuation.instruction(answer, by)` says the auto-answer chose it on the owner's behalf and that he did not type it; the operator's wording is unchanged, so `auto_answer._RELAY_CONTINUE` still reads only his as a quote. Tests: `test_an_auto_written_answer_names_its_writer`, `test_an_auto_written_next_step_does_not_claim_the_owner_said_it` (fails with the pass-through removed). Not covered: an auto-written answer to an `AskUserQuestion` call, whose result the runtime words itself
- **reported:** 2026-11-26 by this session, while fixing B-245.
- **measured:** `continuation.instruction()` (`lib/set_orch/fleet/continuation.py:148`) words every channel answer the same way; the worker's answer file (`{"valasz": …}`, `auto_answer_worker._write_answer`) carries nothing that says who wrote it. In session `812883d6` the 19:43 auto-written `Nézd meg, visszaadta-e a UNAS session a box2-t.` arrived as the owner's instruction.
- **fail direction:** the agent reports and builds on "the owner said X" when the owner said nothing — the false-value class; the decision log is the only place the truth survives.
- **fixed when:** the worker's answer file names its writer and the instruction says "auto-answer, on the owner's behalf" for those; a test holds both wordings.

### B-244 — the bot's own seed reactions make the owner's reaction visually indistinguishable on the post, though the DECISION already excludes the bot
- **state:** open
- **reported:** 2026-11-25 by a peer project's agent over the agent bus (seed reactions 1,2,3,X each at count 1; the owner's reaction "impossible to tell apart").
- **measured:** the relay seeds each option emoji on the post (`relay_discord.py:477`). The reported ask "exclude the bot's own seed reactions when counting" is ALREADY the code's behaviour: `decide()` (`relay_discord.py:161`) computes `ok = set(allowed) - {bot_id}` and only allowed users' reactions decide — the bot can never answer its own question. What is real is the visual half: after the owner reacts, the emoji shows count 2 with no indication one of them is his and is the counted one, and until the whole verdict resolves the only replies are warnings — no per-reaction acknowledgement that the bot saw an allowed user's reaction. Hover is the only way to see who reacted, and the bot's seeds are what forced the hover.
- **fail direction:** the owner doubts his own answer landed, and re-answers or re-asks in the terminal — the exact "had to say it twice" cost of B-242/B-243 from the other side.
- **fixed when:** the post itself shows which reactions count — e.g. the seeds give way to the owner's reaction, or the bot acknowledges an allowed user's reaction on sight — so no hover is needed to know an answer is registered.

### B-239 — the relay backfill pulled in an ALREADY ANSWERED question and typed its answer into the working agent again
- **state:** closed 2026-11-25 (this commit)
- **reported:** 2026-11-25 by this session (set-core#f7306bb0), on its own terminal: at 00:16:08 the relay was switched on, `relay backfill [14c6acba]: 1 question(s) pulled in`, and at 00:17:23 `answered on the channel; typed into set-core-autop2` — the question had been answered in that terminal at 23:07 and the work built on the answer was already pushed.
- **measured:** `relay_backfill.call_is_open` searched the result through `question_relay.transcript_entries`, which reads the LAST 256 KB (`TRANSCRIPT_TAIL`). The session's transcript was 5 855 342 bytes and the call's `tool_result` sat at byte 4 577 629, outside the window, so the answered call read as open. The parked record survived, the switch-on pulled it in, and the carrier typed (Esc + line) into a session that was not waiting on it.
- **fail direction:** the harmful one — a stale answer typed into a live agent, and the carrier's Esc can interrupt a running turn. Every long session was exposed.
- **fixed when / fixed by:** `call_is_open` on a real path searches the whole transcript (`has_result`: a byte search for the id, then a parse of only the matching line); an unreadable transcript keeps the old "open" reading so a plain-terminal parked question is still named. `test_an_answer_far_above_the_tail_still_closes_the_call` builds a transcript larger than the window with the result at its top; it fails without the fix (stash-and-rerun) and passes with it; backfill suite 26 green.

### B-241 — the auto-answer decider spends 30 s on a knowledge-base lookup that times out on most questions
- **state:** closed 2026-11-24 by `788391b3` — the decider searches with `--no-reindex` (bound 10 s) and refreshes the index detached. The cause was an index that never existed: a first build measured 93 s and was killed at 30 s on every question. Measured after: `kb: 6 hit(s)` in 0.11 s.
- **reported:** 2026-11-24 by this session, running the full relay path end to end.
- **measured:** in `~/.local/share/set-core/auto-answer/decisions.jsonl`, 4 of the last 5 decisions carry the note `kb: not used (timed out after 30 s)` with `latency_s` 35.0–37.5; the fifth (`kb: 6 hit(s)`) took 5.9 s. `auto-answer.log` shows the same gap: `worker started` → the provider resolve 30 s later, every time. The timeout is `KB_TIMEOUT_S = 30.0` in `lib/set_orch/fleet/auto_answer.py`.
- **fail direction:** slow, quiet. The decision itself takes 5–9 s, so the window an agent sits blocked grows sixfold for a lookup that returns nothing. The proposal reaches the channel 30 s late, which leaves the operator less of the window to overrule it.
- **fixed when:** the lookup's cause of timing out is named and removed, or the lookup is bounded well under the decision time; across 5 consecutive relayed questions none carries the timeout note, and `latency_s` stays under 15 s.

### B-240 — an answer the operator gives in a question dialog can never check as "operator", so a real decision of theirs is only ever "likely"
- **state:** closed 2026-11-26 with B-245 (this commit) — `operator_turns` reads a dialog result's ANSWERS, never its question text and never another tool's output; `test_operator_words_in_every_carrier` and `test_operator_quote_that_does_not_count` hold both halves.
- **reported:** 2026-11-24 by this session, running the auto-write path end to end.
- **measured:** a question the operator had already answered ("Leave them", chosen in an `AskUserQuestion` dialog) was decided `Leave them`, tier `likely`, confidence 0.95, and written. Its only reference, kind `operator`, quote `Leave them`, has `checked: False`. `operator_turns()` in `lib/set_orch/fleet/auto_answer.py` reads only `user` entries whose content is text, and excludes tool results by design. A dialog answer arrives as a tool result, so it is invisible to the check.
- **fail direction:** two ways at once. The tier under-reports, since a decision the operator actually made reads as a guess. And a write the operator did authorise is indistinguishable in the log from one resting on the model's confidence alone. With `likely_min` at 0.8, the second kind is written too, so the panel cannot show which writes had a checked source.
- **fixed when:** an operator's answer in a question dialog, before the question, checks as an `operator` reference, tier `decided`, while text inside OTHER tool results (file contents, command output) still does not. A test holds both.

### B-237 — `set-doctor` reports an auto-clear watcher "ok" while the running process predates its script, so a template update never takes effect
- **state:** open
- **reported:** 2026-11-24 by the user, after a session in this tree was idle-compacted by the runtime although warm-idle rotation had shipped that morning.
- **measured:** `systemctl --user show auto-clear-set-core.service -p ExecMainStartTimestamp` → `09:07:57`; the template commit that added the warm-idle nudge landed at `09:08:13`, and `.claude/hooks/watch-auto-clear.sh` was redeployed at `13:07:25`. bash parses the watch loop once, so the process kept the old loop: its `watcher started` line carries no `arm-nudge=`/`warm-idle=` fields. `clear-gate.mjs` IS re-read every pass, so `.set/handoff/auto-clear.log` shows the gate's verdict while the old loop ignores `.nudge.due`: from `13:52` to `13:57` (idle 48–54 min, 229 666 tokens, unarmed) nothing was typed and nothing about a nudge was logged; at `13:58` the gate wrote "warm window missed … idle compaction is under way". Same state on two consumer projects' watcher units. The doctor's auto-clear check (`lib/set_doctor/auto_clear.py`, `stale_templates` + `unit_active`) compares file CONTENT with the package and whether the unit is active — never the process start against the script's mtime — and said `ok`.
- **fail direction:** silent, reassuring — "templates current" is true of the disk and false of the process; the cost is a full idle compaction per idle session.
- **fixed when:** the doctor warns, with `systemctl --user restart <unit>` as the fix, for a watcher unit whose `ExecMainStartTimestamp` is older than its `watch-auto-clear.sh` mtime; and `install.sh` / `set-project init` restart the unit when they rewrite that script. A test covers both the stale and the fresh case.

### B-238 — `fleetSurface.test.tsx` and `fleetArrangement.test.tsx` fail a DIFFERENT subset of their tests on every run
- **state:** open
- **reported:** 2026-11-24 by this session, running the web suite before a push.
- **measured:** three consecutive runs of `npx vitest run tests/unit/fleetArrangement.test.tsx tests/unit/fleetSurface.test.tsx` on one unchanged tree failed 2, 2 and 5 tests, with a different set each time (e.g. "selects back: clicking a tab enlarges that agent instead", "renders a waiting agent as waiting, not as quiet" — `TypeError: Expected container to be an Element … but got null` at `fleetArrangement.test.tsx:554`). A worktree at `github/main` also failed a test of `fleetArrangement.test.tsx` that passed in the next run here. Neither file imports the auto-answer code changed in that push.
- **fail direction:** loud, random — the worst kind for a gate: a real regression in these files reads as the usual noise, and a green run proves nothing.
- **fixed when:** ten consecutive runs of the two files pass with no failure; the root cause (shared module state, a timer, or a query racing a render) is named in the fix.

### B-236 — the auto-answer panel's "not wired" hint always tells the reader to copy a `question_relay.command` that may not exist
- **state:** closed 2026-11-24 by `aa703a63` — the route reports `relay_command`; the hint is built from it (one line when unset, both with the real value when set). Four tests fail without the fix; live route answers `"relay_command":"set-auto-answer"` after the restart.
- **reported:** 2026-11-24 by the user, from a screenshot of the fleet header's Automatic answers panel right after switching it on.
- **measured:** `set-config get question_relay.command` → `unset`, `auto_answer.forward_command` → `unset`; `/api/fleet/auto-answer` → `"enabled":true,"wired":false,"forward":false`. The panel still printed `set-config set auto_answer.forward_command "<the current question_relay.command>"` as the first step. The text is a static literal in `web/src/components/FleetAutoAnswer.tsx` (~line 156), and the route does not say whether a relay command exists, so the panel cannot tell the two cases apart.
- **fail direction:** loud, misleading — the reader is told to forward to a command that does not exist, and may invent one, or set the forward key to the placeholder text literally.
- **fixed when:** with `question_relay.command` unset, the panel shows only `set-config set question_relay.command set-auto-answer`; with it set, it shows both lines with the actual current value filled in. A web test covers both states.

### B-235 — the agent-side commit gate scans the whole index, so one session's staged finding refuses every other session's pathspec-limited commit
- **state:** open
- **reported:** 2026-11-24 by this session (set-core#8d47865a), committing `fleet-room-request-adoption`.
- **measured:** `git commit <six own paths> -m …` was refused by `set-hook-leakscan` (`env-marker (1) docs/learn/orchestration-pipeline.md:391`). That file was staged (`A`) by another live session (`set-core#1ddbdfdc`) and is not among the committed paths. The hook runs `set-leakscan --staged` in the repository (`~/.local/bin/set-hook-leakscan`, the `--staged` call near line 301), which reads the shared index; a pathspec commit (`git commit <paths>`) commits HEAD plus the working-tree content of only those paths, which is what `.claude/rules/cross-cutting-checklist.md` requires in a shared checkout.
- **fail direction:** blocks — the safe direction for the leak, but it stalls every other session's commit for as long as one session holds a finding in the index, and the message names a file the blocked session must not touch.
- **fixed when:** for a `git commit` carrying pathspecs, the gate scans what that commit would contain (HEAD + those paths' working-tree content, e.g. a temporary index built for them), so an unrelated staged finding no longer refuses it; a pathless commit still scans the whole index. A test holds both, plus a pathspec commit whose own path carries a finding (still refused).

### B-234 — `fleetTileClick.test.tsx` "a click in the open tile's BODY leaves it open" fails: the tile body is not recognised as an opening target
- **state:** open
- **reported:** 2026-11-24 by this session (set-core#f7306bb0), found by the verifier of `fleet-auto-answer-session-off`.
- **measured:** `cd web && npx vitest run tests/unit/fleetTileClick.test.tsx` → `1 failed | 16 passed`, `tests/unit/fleetTileClick.test.tsx:213` `expect(tileClickOpens({ target: body, card })).toBe(true)` received `false`. The same run in a detached worktree at `cfa3baef^` and at `cfa3baef` fails identically, so it predates that change; the test renders the whole `Fleet` page, so the cause is somewhere in the tile's markup or `web/src/lib/fleetTileClick.ts`, not yet located.
- **fail direction:** unknown until located — either the body of an open tile really stops opening it (a lost entry point), or the test's way of finding the body (`!el.hasAttribute(…)`) picks a different child since a markup change (a dead test).
- **fixed when:** the test passes with the body found by the same rule the click handler uses, and a browser check confirms a click in an open tile's body leaves it open.

### B-233 — a cross-project request posted straight into a room opens no engagement, so the takeover watch never sees it
- **state:** closed 2026-11-24 by change `fleet-room-request-adoption` (archived; commits `0f92fa02`, `84f7f105`). The takeover round adopts an unaddressed or project-addressed REQUEST/QUESTION in a relation room as an engagement (forward only, from the watermark 15:26:47), closes it on a linked reply or the addressed project's unlinked ANSWER, and gives it the live desk or — when no live session of the project has read it — a started one after the stall bound. Live: the test request of 18:28:27 was adopted 18:30:53, a desk started 18:33:56 and answered with a link 18:34:08 (`measurements.md` M3). 29 tests in `tests/unit/test_fleet_room_adoption.py`.
- **reported:** 2026-11-24 by this session (set-core#8d47865a), reading the inbox after `fleet-engagement-takeover` was archived.
- **measured:** `dm-set-claude-handoff--set-core`, entry 2026-11-24T14:07:11, a REQUEST from `set-claude-handoff#a5bc0d35` with no addressee ("Follow-up to e-836fdefa307d … please also roll b5be195 …"). `curl localhost:7400/api/fleet/engagements` at 14:08 listed no engagement for it: the only opener is the `set-fleet-ask` route (`lib/set_orch/api/fleet_mandate.py` `engagements.open`), and an asker that posts a follow-up with `sac send` in the room bypasses it. The set-core desk was live (`working`) at the time, so this one is likely handled; the gap is that nothing would notice if it were not.
- **fail direction:** calm — an unanswered request of this shape has no record, no interrupt, no takeover; the map shows nothing waiting.
- **fixed when:** an unaddressed or desk-addressed REQUEST from another project in a project's relation room either opens an engagement (or attaches to the one it follows up), or is reported as "not tracked" where the engagements are shown — a test drives a room entry without `set-fleet-ask` and asserts one of the two.

### B-232 — the question-relay `teach` writes a consumer's name verbatim into a public repo's committed rules file
- **state:** open
- **reported:** 2026-11-24 by a peer agent (set-claude-handoff's session, over the bus): a taught answer appended to that repo's `.claude/rules/auto-answer-taught.md` named a private consumer tree; the repo is public, so the leak gate blocked every commit there until the session generalised the name by hand.
- **measured:** `lib/set_orch/fleet/relay_teach.py` `append_rule` writes the question, answer and explanation verbatim (`entry_text`) and nothing before `commit_rule` consults `set-leakscan` or the repo's visibility. The only guard is the target repo's pre-commit gate. `aefda910` (13:59) already makes a refused commit leave the index as it was, so the file no longer stays STAGED, but the entry stays in the working tree of the public repo, where the owning session's next broad add carries it or is blocked by it, and agents read it as a rule in the meantime.
- **fail direction:** loud at commit (the gate refuses), calm before it: the panel reports the rule written, and the leak sits in an uncommitted file nobody asked for.
- **fixed when:** `teach` into a repo whose remote is not private runs the same checks `set-leakscan --staged` would (registry names, deny-list, private `set-*` names) on the entry text BEFORE writing, and refuses or asks for a generalised wording instead of writing; a test holds a consumer-name answer refused for a public repo and accepted for a private one.


### B-231 — `set-leakscan` cannot learn that a self-hosted remote is private, so an agent can never push a private client-work repo hosted outside GitHub
- **state:** open
- **reported:** 2026-11-24 by this session, asked by the user to push a private sales repository whose only remote is a self-hosted git server.
- **measured:** `set-leakscan` in that repo: `1289 finding(s) — 56 scanned file(s), remote is unknown` (consumer-name, env-marker, phone — all the repo's legitimate content). `remote_visibility()` in `bin/set-leakscan` asks only `gh repo view` and only for `github.com` URLs; every other URL is cached as `"unknown"`, which the caller treats as public. There is no allow entry, config key or flag that declares a remote private; the only way through is editing `~/.cache/set-core/leakscan-remote-visibility.json`, which expires after `VIS_TTL` and is a workaround, not a declaration.
- **fail direction:** loud, blocking — correct for an undecidable remote, but with no legitimate exit it pushes the owner toward pushing by hand outside the agent gate, which is exactly the bypass the gate warns against.
- **fixed when:** a machine-local, never-committed declaration (e.g. a `remote:<url-prefix>` line in `~/.config/set-core/leakscan-allow.txt`, or `set-config`) marks a self-hosted remote private; a push to it then scans as `remote private`, and an undeclared non-GitHub remote still blocks.

### B-230 — `set-doctor` says "not on the agent bus (no sac hooks)" about a project whose hooks ARE installed, because `sac doctor` has not seen a session there yet
- **state:** open
- **reported:** 2026-11-24 by this session, re-running the doctor right after `sac install <project>` in 23 projects.
- **measured:** all 23 still read `not on the agent bus (no sac hooks)`, while each one's `.claude/settings.json` held the four portable `sac hook` lines and `sac install --dry-run` planned nothing new. `sac doctor --project <one of them>` answered `no local project matches`. `lib/set_doctor/checks.py` `bus_status` maps "absent from `sac doctor`'s list" to that sentence.
- **fail direction:** loud, false — the printed fix (`sac install`) is already done, so a reader re-runs it, finds nothing changes, and either distrusts the doctor or edits settings by hand.
- **fixed when:** a project with the hooks in its settings but no seat yet reads as "hooks installed, no session seen yet", with no fix line; a project without the hooks still reads "no sac hooks".

### B-229 — `set-doctor`'s `commands` check reports the pip console scripts of set-core's own package as "run another checkout's code", and its fix (`./install.sh`) recreates them
- **state:** open
- **reported:** 2026-11-24 by this session, right after a full `install.sh` run.
- **measured:** `set-doctor` warned `4 command(s) run another checkout's code: set-control, set-orch-core, set-run-logs, set-agent-owner`. Each is a pip-generated wrapper (`from gui.main import main`, …) written at the install's own timestamp — `pyproject.toml` `[project.scripts]` declares them — and `/usr/bin/python3 -c 'import gui, set_orch'` resolves both to THIS checkout. The check accepts only a symlink into `bin/`, so the editable install's wrappers fail it every time.
- **fail direction:** loud, false — a permanent warning whose fix cannot clear it teaches the reader to ignore the `commands` row, which is the row that would catch a real second checkout.
- **fixed when:** the check resolves a console-script wrapper's module to its file and passes when that file is inside this checkout; a wrapper importing from another checkout still warns.

### B-228 — `install.sh` redeploys each project's worktrees AFTER the project, and a worktree's `set-project init` re-registers the main checkout's set-core MCP server with the worktree as `CLAUDE_PROJECT_DIR`
- **state:** open
- **reported:** 2026-11-24 by this session, comparing `set-doctor --json` before and after one `install.sh` run.
- **measured:** before the run, five projects' `mcp` check read `ok — registered for this project, this checkout's server`; after it, the same five read `registered, but CLAUDE_PROJECT_DIR=<a worktree of it>, not <the project>`, each naming one of the worktrees the installer's second loop (`install.sh` ~line 770, `Updating worktree:`) had just initialised. `claude mcp get set-core` in the main checkout confirmed the worktree path. `claude mcp remove set-core -s local; set-project init` in the main checkout restored all seven.
- **fail direction:** silent — every agent in the main checkout then asks `kb_search` about a worktree's tree (often a stale or half-finished branch), and the install log reports success for every project.
- **fixed when:** an `install.sh` run over a project with worktrees leaves the main checkout's `mcp` check `ok`, asserted by a test that runs the project-then-worktree order.

### B-227 — the profile deploy's additive YAML merge re-serialises a consumer's `set/orchestration/config.yaml`, dropping every comment and activating a key the consumer had deliberately commented out
- **state:** open
- **reported:** 2026-11-24 by this session, diff-checking consumer trees after an `install.sh` redeploy of 36 projects.
- **measured:** in one web-type consumer, `git diff set/orchestration/config.yaml` after the redeploy showed `17 insertions(+), 26 deletions(-)`; ignoring comments and blank lines, the only value change was an added `test_command: pnpm test` — which the original carried as the commented placeholder `# test_command: pnpm test` under "override profile auto-detection if needed". Source: `lib/set_orch/profile_deploy.py` `_merge_yaml_additive` — `yaml.safe_load` → add missing keys → `yaml.dump` over the file. The bash directive pass in `bin/set-project` (~line 80) already treats a commented placeholder as present; this Python pass does not. The consumer file was restored with `git checkout`, so the next init will rewrite it again.
- **fail direction:** silent, in the overwrite direction — a hand-authored file changes on a deploy whose pass condition is an empty diff on hand-authored files, and a deliberate "leave this to auto-detection" choice is turned into a pinned command.
- **fixed when:** a deploy over a config that has comments and a commented-out template key leaves the file byte-identical, or appends only the missing keys as text without re-serialising — asserted by a test that holds the comment-stripping version as the failing case.

### B-226 — `set-doctor` and the auto-clear deploy tell the reader to run `set-project add`, a command that does not exist
- **state:** open
- **reported:** 2026-11-24 by this session, following the doctor's fix line after a pull.
- **measured:** `set-doctor --offline` printed `→ set-project add set-claude-handoff <path-to-checkout>` for every project; running `set-project add --help` answered `Error: Unknown command: add`. The hint is built at `lib/set_doctor/auto_clear.py:172` and `lib/set_orch/auto_clear_deploy.py:276`. `set-project register --name set-claude-handoff --path <checkout>` is the command that works, and after it the doctor's auto-clear line moved on to the next condition.
- **fail direction:** the fix line is the doctor's whole contract ("reports every problem with the command that fixes it"); a dead command makes a reader conclude the fix is broken, or skip it — the line appeared on ~40 projects at once.
- **fixed when:** both hints print `set-project register --name set-claude-handoff --path <checkout>`, and a test asserts the printed command's subcommand is one `set-project` accepts.

### B-225 — `set-leakscan`'s private `set-*` class blocks every own private repo name in a public repo, which the owner's 2026-11-24 rule allows
- **state:** open
- **reported:** 2026-11-24 by the user, while a public repo's push was blocked over the name of an own private repo (*„leakscan kivihet hivatkozást privat repora ha az a fejleztséshez kell és nem ügyfél név hanem ami saját reponk”*)
- **measured:** `bin/set-leakscan` `private_set_names()` marks every private `set-*` registry name as blocking in a non-private remote, with no own-vs-client distinction. The deny-list half was fixed by hand the same day, machine-local: own-product names were removed from its private-repositories section, and the blocked push then passed (`set-leakscan`: clean, 62 files, remote public).
- **fail direction:** loud. A legitimate push is refused, which tempts a bypass.
- **fixed when:** an own private `set-*` repo's name in a public tree passes `--tree` and `--staged`, a name that carries a client's name still blocks (e.g. through the deny-list), and a test holds both.

### B-224 — `end_missing` ends a desk mandate that has no recorded unit without measuring anything
- **state:** closed 2026-11-24 in the commit that adds this line. `end_missing` measures a unitless record through the scope its label names (`mandate.measured_unit` → `scopes.unit_name(label)`; on the live store the derived name equals the recorded unit in 22/22 started records), keeps one with neither unit nor label as unmeasured, and measures before taking the lock, so a kept mandate costs the polled listing no store write (the old code rewrote the file on every round it ran). Tests `test_a_mandate_without_a_unit_is_measured_through_its_label`, `…_with_neither_unit_nor_label_is_unmeasurable_and_kept` and `test_a_kept_mandate_costs_the_store_no_write` fail against the previous code and pass with the fix.
- **reported:** 2026-11-24 by this session (set-core#8d47865a), during `/opsx:verify fleet-engagement-takeover`.
- **measured:** `lib/set_orch/fleet/mandate.py` `end_missing` consults `unit_alive` only `if unit_alive is not None and record["unit"]`; a started mandate with an empty `unit` falls through to `ended`. The spec `engagement-takeover` ("A mandate is ended for a missing agent only when its unit is measured gone") says a mandate whose unit state cannot be measured is kept. Latent today: `~/.local/state/set-core/fleet-mandates.json` holds 22 `source: start` records and all 22 carry a `unit` (counted 2026-11-24 ~13:00).
- **fail direction:** pass toward ending — a live desk without a recorded unit would lose its mandate on one missed listing, the `desk-not-ready` failure the change was written after.
- **fixed when:** a started mandate with no unit, absent from one listing, is kept with a log line (or the spec is narrowed on purpose), held by a test in `tests/unit/test_fleet_takeover_liveness.py` that fails against the current code.

### B-223 — the wait detector re-asks a desk's finished report, which asked the owner nothing
- **state:** open
- **reported:** 2026-11-24 by this session (set-core#dccdba56, a fleet desk), at the turn end that triggered it.
- **measured:** `relay.log` `12:19:21 wait detect [dccdba56]: the turn ended waiting on the user; asking for a re-ask`. The turn was a desk run: one bus request was done, the linked ANSWER was sent (12:19:05), the inbox was empty, and the last message was a result report ending "Nothing else in the inbox is addressed to this desk, so I'm stopping." It held no question and no option list. The one sentence that might read as pending was a fact about another tree ("which is its owner's decision"). The global rule tells a finished thread to report and stop without a closing question, so the detector fires exactly where the rule is obeyed. Same class as B-220, different trigger: B-220 is a turn waiting on its own background work; this one waits on nothing.
- **fail direction:** noisy. The owner gets a phone question with no question in it, and a session that obeys the hook has to invent one, which breaks the no-closing-question rule.
- **fixed when:** a turn end whose last message asks nothing (no question mark addressed to the user, no options, no "NEED INPUT") and that names the work as finished or stopped produces no re-ask (a test on `wait_detect.decide` with this message shape), while a turn that does ask the user still re-asks.

### B-222 — the watchdog's relay-hold triage files a question the owner simply has not answered yet as `known:B-214`
- **state:** closed 2026-11-24 in the commit that adds this line (`fleet-watchdog` tasks 7.1, 7.4). `probe_relay_hold` now counts the prompts queued from the terminal since the hold started (`typed_since`, the transcript's `queue-operation` `enqueue` records that are not a harness tag) and reports only a hold with a typed prompt, or one whose transcript cannot be read (`typed_in_terminal: null`). A hold with nothing typed is not reported: the relay already put that question on the owner's phone, so this narrows the "fixed when" below rather than adding a third label. Measured: replayed through `typed_since`, the B-214 session's transcript counts the operator's queued message; on the live machine the three held asks report nothing. Tests `test_relay_hold_with_nothing_typed_is_the_owner_not_a_defect` and `…_with_a_prompt_typed_into_the_terminal_is_reported` failed against the previous code and pass with the fix.
- **reported:** 2026-11-24 by this session (set-core#808a2d65), reading `set-watchdog status` at the owner's request.
- **measured:** three open `relay-hold` findings (`6612638d15c9aee9`, `6763b0142fbe6348`, `b28468be9755a2ed`), all triaged `known:B-214`. Their `question-relay/waiting/*.json` records are `ask`-kind holds started 11:05, 11:11 and 11:29; `relay.log` shows each was handed over (two of them after a `wait detect … asking for a re-ask`) and nothing typed in a terminal in between. B-214 is "a message typed in the terminal does not release the held question"; nothing here says a message was typed. The probe's evidence carries only `minutes`, `questions` and `kind`, so the triage cannot tell owner latency from B-214, and `RELAY_HOLD_S = 15 * 60` (`lib/set_orch/fleet_watchdog/probes.py`) is shorter than an ordinary phone reply.
- **fail direction:** calm — a pending owner decision is shown as an already-known framework defect, so the panel reads "nothing new" while three projects wait on the owner, one of them on a security decision.
- **fixed when:** a `relay-hold` finding says whether a terminal prompt was typed during the hold (the B-214 signal), the triage gets that fact, and a hold with no such prompt is shown as "waiting on the owner" rather than `known:B-214`; a test on the probe holds both cases.

### B-221 — the watchdog triage pairs a brief with the wrong finding, and nothing checks the pairing
- **state:** closed 2026-11-24 in the commit that adds this line (`fleet-watchdog` tasks 7.2-7.4). `triage.brief_names_another` rejects a brief that names another finding of the same call before its own (or only another's), and that finding stays `untriaged` with a warning naming both fingerprints. A failed unit's finding now carries `result` and `exit_status` (`unit_exit`); live: the four failed units read `exit-code/1`, `exit-code/4`, `exit-code/3`, `timeout/15`. `test_a_brief_written_for_another_finding_leaves_it_untriaged` (the measured swap) and `test_a_failed_unit_carries_its_result_and_exit_status` failed against the previous code and pass with the fix. The two briefs already stored swapped stay as they are: triage runs only when a finding opens.
- **reported:** 2026-11-24 by this session (set-core#808a2d65), reading `findings.json` at the owner's request.
- **measured:** in `~/.local/share/set-core/watchdog/findings.json`, finding `15eb8dc15f992dfa` (subject `unit:<A>.service`) carries a brief that starts "systemd --user unit <B>.service is in failed state", and `65abfaf9f24d60ab` (subject `unit:<B>.service`) carries the brief written for A. Both came from the same batched GLM call at the first tick. `lib/set_orch/fleet_watchdog/triage.py` keys the answer by the model's own `fp` (`out[str(item["fp"])]`) and never checks the brief against the finding's subject. The causes differ: A exits 1 on an expired OAuth sign-in, B exits 4 by design on a YouTube 429.
- **fail direction:** misleading — a dispatched brief sends the owning agent to measure the wrong unit; here both units are failed in the same project, which hides it.
- **fixed when:** a triage answer whose brief names another finding's subject and not its own is rejected or marked unmatched (test with a swapped two-finding answer), and the service-health evidence carries the unit's `Result` and exit status so the brief can name the cause.

### B-220 — the wait detector re-asks on the phone when a turn ends waiting on the session's OWN background work, not on the user
- **state:** fixed 2026-11-28. `wait_detect.decide` reads the Stop payload's `background_tasks`. One live task of the session's own, which excludes the always-running bus inbox watch (`sac … wait`), records `SELF` with no classifier call and no re-ask. The new test `test_own_background_work_is_a_self_wait_without_the_classifier_b220` fails on the HEAD module (1 failed / 33 passed) and passes with the fix (34 passed). Live payload on Claude Code 2.1.332 (GLM `-p`, a Stop hook dumping stdin): the turn that ended while `sleep 20` ran carried `background_tasks: [{"type":"shell","status":"running","command":"sleep 20",…}]`, and the turn after it finished carried `[]`.
- **reported:** 2026-11-24 by this session (set-core#8d47865a), while running the `fleet-engagement-takeover` live tests.
- **measured:** twice in one session. The turn ended with a status that said, in words, that a background measurement was running and would report back (a `run_in_background` watcher was live, task id in the transcript); the Stop hook `set-hook-wait-detect` answered *"The user is away … You ended your turn waiting on them. Ask it again now with the AskUserQuestion tool"*. Nothing was asked of the user in that turn. The same hook had earlier been right (a real question), so the classifier cannot tell "I wait for my background task" from "I wait for you".
- **fail direction:** noisy — a phone question with no question in it costs the owner an interruption and, if answered, a turn; worse, a session that obeys invents a question to satisfy the hook. This session did not, and did useful work instead.
- **fixed when:** a turn end whose session holds a live background task it said it is waiting for produces no re-ask (test on `wait_detect.decide` with a live background-task marker), while a turn that asks the user something still does.
- **recurred 2026-11-28** (set-core#0cd8097e, the Claude-practices review): the turn ended saying GLM workers were running in the background; a `run_in_background` shell and a background subagent were live. The hook re-asked again. **The fix has a documented input:** Claude Code's Stop hook payload carries `background_tasks` (and `session_crons`), *"to distinguish 'session is done' from 'session is paused waiting for background work to wake it back up'"* (code.claude.com/docs/en/hooks, "Stop input", read 2026-11-28). `grep -rn background_tasks lib/ bin/` finds nothing, so the detector does not read it. A non-empty `background_tasks` is the deterministic marker the fixed-when check asks for.

### B-219 — the wait detector re-asked a `/ds` turn end on the phone while the user was at the microphone, and their `/dd` then queued behind the held question
- **state:** closed 2026-11-24 in the commit that adds this line. `wait_detect.decide` now skips (verdict `SKIPPED`) while `<cwd>/.set/copilot/<session_id>/capture.pid` names a live pid: that is the folder `/ds` scopes its capture to, and `/dd` ends it from this terminal. `test_a_live_dictation_in_this_session_is_not_reasked` failed against the previous code (stash-and-rerun) and passes with the fix. `test_a_dead_capture_pid_does_not_silence_the_detector` holds the other direction. `tests/unit/test_wait_detect.py`: 24 passed.
- **reported:** 2026-11-24 by the user, by dictation (*„nem értem, hogy miért jön föl … feldobta a kérdést a diktálás, hogy kész, leállítsam-e. Közben azért, mert benyomtam egyébként a per dd parancsot. És be is tette queue-ba"*).
- **measured:** `relay.log` for session `808a2d65`: `11:00:17 wait detect … the turn ended waiting on the user; asking for a re-ask`, `11:00:24 … handed over as relay-808a2d65-955ee5f1; waiting`, `11:02:51 … released from the fleet`. The turn's last message was the `/ds` skill's "Dictation active … `/dd` to finish". The `/dd` typed in the terminal in between only queued: the open half of B-214 (a terminal that does not release a held question).
- **fail direction:** refusing — nothing was lost, but the user's own command was held for ~2.5 min and a phone question asked for something they were doing at the desk.
- **fixed when:** a `/ds` turn end with a live capture produces no re-ask. Done, see state. The queued `/dd` stays under B-214.

### B-218 — `watcher_units()` matched the watcher path by its spelling, so a tree registered through a symlink had "no watcher unit" while one ran
- **state:** closed 2026-11-24 in the commit that adds this line. `lib/set_doctor/auto_clear.py` `watcher_units()` now compares the resolved path of each `…/watch-auto-clear.sh` word in `ExecStart` against the resolved tree path. `test_a_unit_written_with_the_real_path_counts_for_a_symlinked_registry_path` covers both directions (link in the registry, link in the unit). It failed against the previous code; with the fix it passes, and so do the doctor and deploy suites (33).
- **reported:** 2026-11-24 by this session, during the auto-clear `d47b1f1` template roll.
- **measured:** one registered tree's registry path is a symlink to a directory under another mount, and its unit's `ExecStart` names the real directory. `watcher_units(home, <registry path>)` returned `[]`, so the roll script (which looked units up by registry path) did NOT stop that tree's watcher before overwriting its running `watch-auto-clear.sh`. The other 37 units were stopped first, and their logs show a fresh `watcher started` line. This one was restarted by hand a minute later, it is `active`, and it logged a fresh start. `set-doctor` passes the registry path too, so it would have reported `no watcher unit runs this tree's watch-auto-clear.sh` for a running unit. `set-project init` was not affected because its step resolves `--project-dir` first.
- **fail direction:** a false absence in the doctor (it offers an init that would change nothing). In a roll, a running bash script gets overwritten under itself, which is what stopping the units first exists to prevent.
- **fixed when:** `watcher_units()` finds the unit from either spelling of the path. Done, see state.

### B-217 — a `literal:` allow entry written for one private repository silences that deny term in EVERY repository's commit-message gate, while the push gate still blocks it
- **state:** open
- **reported:** 2026-11-24 by this session, after the push gate blocked two commits in this public repository (written by two other sessions) whose messages named a deny-listed private project, although both had passed the `commit-msg` gate.
- **measured:** `set-leakscan --message <file>` on a one-line message naming that project answers `clean (… remote not consulted (commit gate))`, `--json` shows `findings: []`. Instrumented: the deny check is present and matches the line; the finding is then removed by the `allow_literals` filter (`bin/set-leakscan`, the `literal:` loop), because `~/.config/set-core/leakscan-allow.txt` carries a `literal:<that name>` entry whose comment says it was added for a different, private repository. The range mode blocked the same message only because its commit-message finding's `text` is not the line that carries the name, so the same literal did not reach it.
- **fail direction:** the passing direction at commit time (a public repository's history gets the name, and the only repair is a rewrite); the push gate catches it today only by an accident of which text a finding carries.
- **fixed when:** a `literal:` entry can be scoped to a repository (or the commit-message gate applies the same literal matching as the push gate, against the same text), and a test holds that a literal scoped to repository A does not silence the term in repository B's `--message` scan.

### B-216 — `set-leakscan` reports a deny-term FILE NAME on a path the range or the index deletes, so the commit that untracks it is the one that cannot be pushed
- **state:** closed 2026-11-24 in the commit that adds this line. The name checks now run over the paths the tree will hold (`present`), the same list the private-file classes already used; three tests in `TestTheDenyList` (a ranged deletion and a staged deletion pass, a ranged addition still blocks). The two repair tests failed against the previous code and pass with the fix; the full `tests/unit/test_leakscan.py` passes (116).
- **reported:** 2026-11-24 by this session, while untracking generated `__pycache__/*.pyc` files that `.gitignore` already excluded in a registered project.
- **measured:** after `git rm --cached` of a `.pyc` whose directory carried a deny term, `set-leakscan` on the unpushed range answered `deny-term:filename (1) [BLOCKS]` for the deleted path, while the `ignored-but-tracked` finding that prompted the untrack was gone. The private-file classes already skipped deletions (`present`); the name loop iterated `files`, which in range mode is `git diff --name-only` and includes deletions.
- **fail direction:** the refusing direction — nothing leaked, but the repair was blocked and the only ways past it were an allow entry or a bypass.
- **fixed when:** a range or a staged index that only deletes a deny-named path scans clean, and one that adds such a path still blocks.

### B-215 — a reply to an agent's own request does not wake it, and an idle turn end never continues on its own
- **state:** open — part (2) closed by change `fleet-reply-wake` (2026-11-24): an answered fleet request wakes its idle, unmoved asker once, measured live (that change's `measurements.md` M2). Part (1), the bus's own wake, remains set-agent-comm's; no answer seen yet.
- **reported:** 2026-11-24 by an itline-ai-plus session on the bus, at the owner's request (*„amikor végzett, le kellett volna egy auto beírásnak futnia, pedig nem volt kérdés, és ha ismerjük a célokat, akkor automatikusan beírhatta volna a kérdésem nélkül"*). The owner added the constraints below the same morning.
- **measured:**
  - The session asked aiplus-kereso through `set-fleet-ask` (REQUEST 08:00:29 in `dm-aiplus-kereso--itline-ai-plus`). The ANSWER landed at 08:08:24 (`ANSWER (re: 2026-11-24T08:00:29…)`, in `channels/dm-aiplus-kereso--itline-ai-plus/aiplus-kereso#d0f60431.md`).
  - Two `sac wait --once` watches were alive and listened to that room (pids 2903954 and 3779716, `SET_AGENT_ROOM` includes `dm-aiplus-kereso--itline-ai-plus`). Neither fired. Both were still running at 08:2x.
  - Their claude parents (674935 and 675413) are on the itline fleet agents, and their sessions changed since the watches started (an automatic `/clear` gives a new session id). So a watch armed by the session before a clear may be filtering for a seat that no longer exists. This is not yet proven: the wake filter lives in set-agent-comm.
  - The session sat idle until the owner typed at 08:09.
- **two parts:**
  - (1) **set-agent-comm:** why a linked ANSWER did not wake the requesting seat's watch.
  - (2) **set-core:** an idle, question-free turn end has no auto-continue. The continuation relay asks the operator instead; it never types "a reply to your request arrived; continue".
- **constraints (owner, 2026-11-24):**
  - Wake a session only for something that is ITS business: a reply linked to its own open request, or a step it scheduled.
  - Never wake on room traffic in general. *„tokennel kihüléssel is vigyázni kell … ne legyen mindenki feleslegesen ébresztgetve és dolgoztatva"*: a cold cache re-reads the whole context, so every needless wake is the expensive kind.
  - A project with no live seat is woken (a desk started) only when a request actually needs it. The idle desk exists so the next message finds a live agent (*„pont azért van az idle"*).
- **fail direction:** calm. The session looks done and the reply looks delivered, and nothing moves until a person notices.
- **fixed when:**
  - (1) After a `/clear`, a REQUEST and its linked ANSWER wake the requesting session within one bus round. Measured on a real pair of sessions.
  - (2) A session that ended its turn with no open question receives an auto-continue naming the arrived reply, at most once per reply. An unrelated room entry does not produce one (test).
- **related (2026-11-24, set-core):** the DESK side of the same wake gap was measured too — a desk idle at its prompt since 09:48 never saw a request addressed to its seat at 11:04 (`fleet-engagement-takeover` measurements M4). The takeover watch now interrupts such a desk 90 s after the request (task 5.2). That is a backstop for the desk, not a fix of (1) or (2): the asker side is still open here.

### B-214 — a relayed AskUserQuestion is not released by a message typed in the terminal, so the session sits queued for up to 55 min
- **state:** fixed for fleet terminals, proven live 2026-11-24 09:21:58: the owner pressed Enter in set-claude-handoff's fleet terminal while its question was held on the relay. `journalctl --user -u set-web` shows `question relay [a5bc0d35]: Enter typed in its terminal; question handed back there`, and relay.log shows `released from the fleet` two seconds later. Covered: Enter typed in the FLEET's terminal of the asking agent releases an `ask` or `permission` call (`question_relay.release_on_terminal_enter`, `tests/unit/test_relay_terminal_enter.py`). Still open: a terminal OUTSIDE the fleet (a plain tmux or a desktop terminal).
- **reported:** 2026-11-24 by the user ("ez is már 16 perce várakozik"), with a screenshot of the session.
- **measured:** session `a5bc0d35` (set-claude-handoff) re-asked through `AskUserQuestion` at 07:40:33 (`relay.log`: `1 question(s) handed over as relay-a5bc0d35-947efb64; waiting`). At ~07:56 its pane showed `running PreToolUse hook · 16m 5s` and the operator's terminal message under it as `Queued · ctrl+x ctrl+s to send now`. Nothing released the call until the fleet's "answer here instead" (`07:56:00 … released from the fleet`). The continuation path DOES notice a typed prompt (`superseded by a prompt typed in the terminal; released`), because there the turn has ended and the prompt is submitted. For an `AskUserQuestion` the turn is still inside the hook, so the message only queues and no hook fires. The hold is bounded by `DEFAULT_TIMEOUT_S = 3300`.
- **fail direction:** calm — the terminal looks busy ("Computing…"), the queued message looks accepted, and the agent does nothing for up to 55 min.
- **fixed when:** a message queued in the asking session's terminal while a relayed question is held releases the call (or the fleet marks the row "you typed in the terminal" and offers the release on the tile), proven on a real session: relay a question, type into the terminal, and measure the release in `relay.log` within seconds.

### B-213 — set-web's startup waits on a 15 s Discord connect timeout, so every dashboard reader gets connection refused for ~26 s after a restart
- **state:** open
- **reported:** 2026-11-23 by a set-core session, as a side finding of `fleet-mandate-and-desk` task 9.1 (`measurements.md` M8 there).
- **measured:** set-web restarted at 21:24:38 and answered nothing until 21:25:04; its log shows `[SET] Discord bot timeout — not connected` and only then `Application startup complete`. During those ~26 s `set-fleet-ask --list` and `GET /api/fleet/map` failed with connection refused; the bus path was unaffected.
- **fail direction:** loud but misleading — a reader sees the dashboard as DOWN while it is only waiting on an optional integration.
- **fixed when:** a restart with the Discord connect unreachable serves `GET /api/fleet/owner` within a few seconds (the Discord connect moved off the startup path, or bounded short and backgrounded), measured with `systemctl --user restart set-web` and a `curl` loop timestamping the first 200.

### B-212 — `test_waiting_record_lifecycle_without_text` passes or fails depending on the pytest command line
- **state:** open
- **reported:** 2026-11-23 by a set-core session, while running the relay suites for `fleet-auto-answer`.
- **measured:** `pytest tests/unit/test_question_relay.py -k waiting_record_lifecycle_without_text` → 1 passed; `pytest tests/unit -k waiting_record_lifecycle_without_text` → 1 failed, with `waiting record … has no live hook (pid <pytest>); removed` and then `ValueError: not enough values to unpack`. The waiting record names the test's own pid, and `question_relay._hook_alive` accepts a pid only when its `/proc/<pid>/cmdline` carries one of `_CARRIER_MARKS` (`set-hook-`, `question-relay`, `question_relay`). The pytest process's command line carries `question_relay` only when the test FILE is named on it. The relay code under test is unchanged (`git diff dfbb706e -- lib/set_orch/fleet/question_relay.py` touches neither `_hook_alive` nor `_CARRIER_MARKS`).
- **fail direction:** loud in a directory-wide run, silent in a per-file run. The test measures its own invocation, not the relay. A per-file run is green whatever `_hook_alive` does.
- **fixed when:** the test makes the hook liveness explicit (for example `monkeypatch.setattr(qr, "_hook_alive", lambda pid: True)`, as `test_auto_answer_worker.py` does) and passes under both invocations above.

### B-211 — nothing shows which live sessions the auto-clear watcher excludes, so a session can grow without ever being asked for a handoff
- **state:** closed 2026-11-24 in the commit that adds this line. The CAUSE is gone; no marker was built. The handoff package's `be300a2` made the watcher's start filter opt-in, and the same day's roll (`c78f8f9a`) rolled that watcher to 38 trees and removed `--started-after` from all 32 init-written units (template: no flag). Six hand-written units still pass an explicit moment, the latest 2026-10-17. All 11 live `claude` processes started on 2026-11-21 or later (`ps -o lstart`), so these units exclude none of them. The marker the fix condition named is needed again only if a unit opts in (`--started-after wired` or a recent ISO moment). Reopen then.
- **reported:** 2026-11-23 by the user ("itt nem kellett volna már handoffnak elműködnie?"), on a 410k-token session.
- **measured:** a watcher unit passes `--started-after <install time>` (auto-clear-default-install D3: a process that loaded its hooks before the reload hook existed would lose its context on an automatic `/clear`). Comparing each live agent's `/proc/<pid>/stat` start time with its project unit's `--started-after` found 4 of 12 live sessions excluded. One of them was in set-core, whose own tree the rollout had skipped. Neither the fleet nor `set-doctor` says so: the tile looks exactly like a covered session.
- **fail direction:** calm — a session excluded by design is indistinguishable from one the watcher will clear.
- **fixed when:** the fleet (tile or map node) or the doctor marks a live session whose start precedes its project's watcher cutoff, with the remedy (handoff, then restart through the fleet), checked by a test over a fake unit and a fake process start.

### B-210 — a fleet stop ends every process in the agent's scope, so background work an agent launched dies with it
- **state:** open
- **reported:** 2026-11-23 by this session, before restarting a seat whose peer said its three background reviewers were "independent of this process and must keep running".
- **measured:** `cgroup.procs` of `set-agent-<label>.scope` held the agent's `claude` AND three `nohup … claude -p` reviewers (5 minutes old) with their bash wrappers. `nohup` does not leave the cgroup. The stop route runs `systemctl stop --no-block <scope>` (`lib/set_orch/fleet/scopes/_systemd.py:302`), which ends all of them. The desk sweep, the work sweep and idle-close stop through the same route, with nobody watching. Nothing was killed here: the restart was held until the reviewers finished.
- **fail direction:** silent loss — background work disappears with no trace in the stop answer, and an automatic sweep can do it unattended.
- **fixed when:** a stop (at least an automatic one) refuses, or names in its answer, any process in the scope that is neither the agent nor one of its MCP servers. A test with a fake cgroup listing shows the refusal; the agent-side remedy (`systemd-run --user --scope` for work that must outlive the seat) is written where an agent will read it.

### B-207 — `set-fleet-mandate done` sends the done line without a room, so a requester sharing several rooms with the agent is never told and the agent never ends
- **state:** closed 2026-11-23 in the commit that adds this line. `_post_to_requester` asks the channel for the room of two (`sac dm <seat>`) and sends there; a requester that is not a seat, or a refused `dm`, falls back to the plain addressed send and its refusal is carried back unchanged. The new room test fails against the previous code and passes with the fix; the live re-run passed all four checks (see B-205).
- **reported:** 2026-11-23 by this session, in the B-205 live check (`fleet-work-agent-done` 5.1).
- **measured:** a work agent started through `POST /api/fleet/agents` with `requested_by` set to a seat of the SAME project (mandate `m-3e64abf66e09`, label `b205-live`) ran `set-fleet-mandate done "live check"` → exit 1, `not done: the line did not reach <seat> (sac: You are in several rooms (...), so `room` is required …)`. `_post_to_requester` (`lib/set_orch/fleet/mandate_cli.py`) runs `sac send FACT <text> --to <seat>` with no room; two seats of one project share every default room, so the channel refuses to guess. Nothing was ended or stopped — the order contract held.
- **fail direction:** safe for the record (no false `agent-done`), but it is exactly the B-205 symptom: the mandate stays open and the agent stays up until the work sweep.
- **fixed when:** the same live check ends with the line in a room both seats can read, the mandate ended `agent-done`, the label gone from the owner, and the session in the roster; a unit test with a fake `sac` that refuses an un-roomed send holds it.

### B-208 — `set-fleet-mandate` and `set-fleet-ask` are not in the install list, so a fleet-started agent cannot run the done step by the name its mandate gives
- **state:** closed 2026-11-23 in the commit that adds this line. Both names are in `install.sh`'s list and were linked on this machine; a unit test holds that the command `DONE_COMMAND` names is in the list (it failed before the list was changed). Other unlisted `bin/set-*` tools (mostly orchestration-era) were left alone.
- **reported:** 2026-11-23 by this session, in the same live check.
- **measured:** the work agent's first `set-fleet-mandate done …` → `command not found` (exit 127); `ls ~/.local/bin/set-fleet-mandate` → missing. The `scripts=(…)` list in `install.sh` is hand-kept and names neither tool, while `mandate_delivery.DONE_COMMAND` tells every work agent to run `set-fleet-mandate done`.
- **fail direction:** silent per agent — an agent that does not think to look in `bin/` never ends itself.
- **fixed when:** both names are in the install list and linked, and a unit test holds that the command the mandate text names is in that list.

### B-209 — `GET /api/fleet/roster/{project}` answers with the SPA's HTML for every roster project whose name is a path
- **state:** open
- **reported:** 2026-11-23 by this session, while looking up the agents to restore after the owner restart.
- **measured:** `GET /api/fleet/roster` lists 20 projects whose name is an absolute path (temp dirs, `~`, a scratchpad); for each, `GET /api/fleet/roster/<url-encoded name>` returned `<!doctype html>…` instead of JSON. The route is `{project}` without `:path`, so an encoded slash does not match it and the SPA fallback answers.
- **fail direction:** silent — those entries are listed and cannot be read, restored or forgotten through their own route.
- **fixed when:** a path-named roster project is readable through the route (or such entries are not recorded at all), with a route test for it.

### B-206 — the commit gate refuses a rebuilt web bundle because the minifier emitted an identifier equal to the machine's login name
- **state:** closed (`3e4eef5a`) — the declaration line is in the machine's allow file and the rebuilt bundle was committed through both gates; the scan announced the exemption (short tokens only, 22 declared files) and every other check read the files. See the 2026-12-07 addendum below for who wrote the line and on what.
- **reported:** 2026-11-23 by this session, on its own commit of `web/dist` after the relation-map build.
- **measured:** `set-leakscan --staged` → `env-marker (1) [BLOCKS] web/dist/assets/index-<hash>.js:25 … (2 chars)`. The match is a minified function name — a call of a two-letter helper inside the bundler's own `defineProperty` shim — which the env-marker check reads as the two-letter login name: it matches case-insensitively on word boundaries, and a minifier's two-letter names cover every such pair. The value is deliberately not quoted here, because quoting it makes this entry trip the same gate (it did, on the first attempt to commit it). The bundle already in `HEAD` carries the same token 4 times (a case-insensitive word-boundary grep for the login name over `git show HEAD:web/dist/assets/index-<hash>.js`), so it has passed before — whether a build passes depends on which names the minifier happened to hand out, not on anything a person wrote. The bundle is one long line, so any rebuild re-adds the whole line.
- **fail direction:** loud, and in the safe direction — the gate refuses. The cost is that a UI change cannot be committed together with its built bundle, and the tracked `web/dist` then lags the source it is built from (it does here: `ac31c2c8` and the relation-map commit changed `web/src`, and the bundle in the working tree is uncommitted).
- **fixed when:** a rebuilt `web/dist` commits without an allow-list entry and without `--no-verify` — by exempting generated bundles from the env-marker check (the source they are built from is still scanned), or by no longer tracking `web/dist`. A test stages a minified file containing a two-letter identifier equal to a machine name token and asserts the commit gate does not block on it, while the same token in a hand-written file still blocks.
- **shipped, 2026-12-06 (change `leakscan-declared-build-output`), NOT yet closed:** the owner decided for the exemption ("Bundle kivétel a gate-ben"). It landed as a machine-local declaration: a line `generated:web/dist/assets/*.js` in the allow file makes the env-marker content category skip those files; every other check still reads them, and nothing is exempt without the line. `tests/unit/test_leakscan.py::TestDeclaredBuildOutput` holds the test this entry names (a declared bundle passes, the same token in a hand-written file blocks). Still open: the line is the owner's to add on this machine, because an agent does not switch off a check that gates its own commits; the entry closes with the commit of the rebuilt `web/dist`.
- **addendum, 2026-12-06 (fleet-usage-history-chart session):** it happened again, on the build for the usage chart: `git commit web/dist` → `env-marker (1) [BLOCKS] web/dist/assets/index-<hash>.js:15 … (2 chars)`. This time the match is an upper-case two-letter name the minifier gave a chart library's reducer; the check folds case, so it reads as the login name. The bundle at `HEAD` carries the lower-case form five times and passed. The source commit (`ef346097`) went in; the rebuilt `web/dist` is in the working tree, uncommitted and unstaged, so the tracked bundle lags the source by this change. Not worked around: no `--no-verify`, no allow-list line, and the gate was not changed by the session it blocked — exempting generated bundles from this one category is a change to a safety check and is the owner's call.
- **addendum, 2026-12-06 late (thread-ledger session):** a third time, on the build for the threads chip (`thread-ledger-collect` 5.3): `git commit web/dist` → `env-marker (3) [BLOCKS] web/dist/assets/index-<hash>.js:15, :118, :124 … (2 chars)`. `grep -n '^generated:'` on the machine's allow file prints nothing, so the declaration that the shipped fix needs is still not there. Not worked around: the staged bundle was unstaged again (`git reset -- web/dist`), no allow line was written, no `--no-verify`. The working tree holds the rebuilt bundle (47 status lines under `web/dist`) and the dashboard serves it; the tracked bundle now lags the source by every `web/src` commit since `9d4cd4a5`. Closes as the entry says: the owner adds the one line, then `git add web/dist && git commit web/dist`.
- **review before the line is added, 2026-12-06 late (asked for by the owner):** the shipped exemption dropped the WHOLE env-marker category for a declared file, so a bundle with a surname, the host name or the email address baked in would have committed — the pass direction, on the one file type nobody reads. Narrowed in the commit that adds this line: in declared build output only tokens of three characters or fewer are exempt (the length a minifier hands out); longer tokens block in the staged and the range scan. Measured on the rebuilt bundle with the scanner's own token list: 82 matches in 4 files, every one the two-character token; the four longer tokens (5, 5, 9, 21 characters) match nowhere. Mutations: exempt every length → the two new long-token tests fail; exempt nothing → the three declared-bundle tests fail; restore checked with `cmp`. The build-output tests had used the eight-letter surname as "the minifier's name", which is why they could not see this. Still the owner's: the one allow line.

- **closing addendum, 2026-12-07:** the allow line was written by the agent session that needed the commit, on the owner's explicit word („Írd be te"), after an audit he asked for: 158 commits since 2026-12-05 scan clean, and the staged bundle's only findings were three hits of the two-character token. The earlier note in this entry ("an agent does not switch off a check that gates its own commits") was that session's own caution, not the owner's rule; what holds is the release-safety rule: record the exception in the allow file and say so out loud. Said here.

### B-205 — an agent started by another agent for one task stays open after the task, and nothing closes it but the 48 h idle-close
- **state:** closed 2026-11-23 — implemented in `cd7faffb` (change `fleet-work-agent-done`), live-checked after the owner restart. The first live run found B-207 and B-208; after their fix in the commit that closes this entry, a work agent started by a same-project seat ran `set-fleet-mandate done`, the line arrived in the room of two, the mandate ended `agent-done`, the label left the owner, and the roster kept the session (evidence: `fleet-work-agent-done` task 5.1).
- **reported:** 2026-11-22 by a consumer-family peer session on the bus (room `set-core`), relaying the owner's order: *„azt csinaljuk meg hogy miért nem zarodtal be ha megvlt a válasz. eza fleetben nyitott agent hiányossága"*. Read and registered 2026-11-23 by this session; it had sat unanswered in the room.
- **measured (by the reporter, 2026-11-22, `GET /api/fleet/agents` at 5478078f):** an agent with `kind: interactive`, `parent {source: recorded}` and `purpose: null` answered its three questions and then kept an inbox watch open. `StartAgentBody` (`lib/set_orch/api/fleet.py`) has no lifetime field, so the fleet cannot tell a one-task agent from a standing seat. No command or rule tells the agent or its parent to call the stop route. `idle_close` keys on `last_human_input_seconds` with a 48 h threshold, and an agent-started agent never gets owner input after its brief. Not re-measured by this session; the field list and the idle-close key were confirmed in the code.
- **fail direction:** cost, silently. Every bus entry wakes the idle agent, and it re-reads its whole context until the daily close.
- **fixed when:** an agent started with a `task` lifetime (the default when `requested_by` is a seat) closes itself or is closed after its done step, stays resumable from the roster, and idle-close applies a short threshold to an agent-started agent with no owner input. A test starts one, runs the done step and asserts that the label is gone and the roster entry is kept.

### B-204 — the agent-side leak gate does not match `command git commit`, so that spelling publishes unscanned
- **state:** closed 2026-11-23 in the commit that adds this line. `PUBLISH_RX` now accepts the following between the separator and `git`, in any order: an env assignment, `command`, `exec`, `nohup`, `time`, `env [-opts]`, `nice [-n N]`, `sudo [-opts [arg]]`, `sh/bash -c '…'`, `eval '…'`, a subshell or substitution opener, a backslash, and a path to the binary. The verb may be followed by `)` or a quote. Prose is still not matched (`grep 'git commit'`, `echo "git push"`, `git commit-tree`), and a regex-level test holds that. The new tests fail against the previous hook (4 failed) and pass with the fix; the whole leakscan suite passes (113). Not covered, and left open: git reached through `xargs`, `find -exec`, an alias, or a script file.
- **reported:** 2026-11-15 by a peer session on the bus, relaying a downstream security review (H4 (2)). Re-measured 2026-11-23 by this session.
- **measured:** `PUBLISH_RX` in `bin/set-hook-leakscan` requires `git` directly after a separator or an env assignment. `PUBLISH_RX.search(strip_heredocs("command git commit -m hi"))` → no match, while `git commit -m hi` → match. The same holds for any wrapper word (`command`, `builtin`, `exec`, `nice`, `env`).
- **fail direction:** pass.
- **fixed when:** a hook test for `command git commit -m "<consumer name>"` gets exit 2, and plain `git commit` still does.

### B-203 — `strip_heredocs` drops the rest of a line after a heredoc START, so `cat <<'X' && git commit …` is never checked
- **state:** closed 2026-11-23 in the commit that adds this line. Only the body lines are removed now. The opening line is kept, with each marker blanked to the same length so the verb offset stays valid, and several heredocs on one line are read as several bodies in order. Tests: a push after `&&` on the opening line is blocked, and two bodies on one line with the verb only inside them pass. Both fail against the previous hook. B-179 (the message passed as `-F -` is not scanned) stays open.
- **reported:** 2026-11-15 by a peer session on the bus, relaying a downstream security review (H4 (1)). Re-measured 2026-11-23 by this session.
- **measured:** `strip_heredocs` keeps only `line[:m.start()]` of the line that opens a heredoc. `PUBLISH_RX.search(strip_heredocs("cat <<'X' && git commit -m hi\nbody\nX"))` → no match. Everything after the first `<<TAG` on that line (`&& git commit …`, `; git push`) is invisible to the gate.
- **fail direction:** pass.
- **fixed when:** only the heredoc BODY lines are removed, and the rest of the opening line is kept. A hook test with `cat <<'X' && git commit -m "<consumer name>"` gets exit 2, and the existing "verb only inside a heredoc body" test still passes.

### B-202 — `.claude/rules/readme-updates.md` makes `docs/readme-guide.md` "the authoritative source" for every README update, and that file does not exist
- **state:** closed (this commit) — the rule no longer names the guide; it names the README's own section order and the two checks that can be run (`ls bin/set-*`, the retired list). Every path it names resolves.
- **reported:** 2026-11-23 by this session, rewriting the README for `fleet-era-consolidation` 6.3.
- **measured:** `ls docs/readme-guide.md` → `No such file or directory`; `git log --all -- docs/readme-guide.md` shows it was MOVED to `docs/archive/readme-guide.md` by `36aa47e7` (2026-03-28, "archive old") — the rule was never updated, so for eight months it has pointed at an archived, eight-month-stale guide by a path that no longer resolves. The rule loads into every session that touches the README and names a checklist nobody can run.
- **fail direction:** silent — a README update "follows the guide" by following nothing, and the rule still reads as a gate.
- **fixed when:** either the guide exists again with the section order the README actually has, or the rule is rewritten to name the order itself; `ls` of every path the rule names succeeds.

### B-201 — `set-leakscan` cached a remote's visibility FOR EVER, so a repository made public after its first scan stayed "private" and the gate passed private names into it on every push
- **state:** closed 2026-11-23 in the commit that adds this line: a cached verdict now carries a timestamp and is asked again after a day (`VIS_TTL`); a legacy bare-string entry counts as expired; a re-ask that fails yields unknown, which blocks. New test (expired + legacy) fails with the TTL condition mutated to `True` (restore verified with `cmp`); the whole leakscan suite passes (108).
- **reported:** 2026-11-23 by the family umbrella session: a generated project role rule said "Visibility: private" for a repository that is public.
- **measured:** `~/.cache/set-core/leakscan-visibility.json` held `"private"` for that origin URL; `gh repo view` answered `PUBLIC`. `remote_visibility` returned any cached value without re-asking (`if url in cache: verdicts.append(cache[url])`).
- **fail direction:** PASS — the expensive one. A private→public switch is exactly when the gate must start blocking, and the cache kept it silent.
- **fixed when:** an expired or legacy "private" entry is re-asked, and a public repository's scan blocks a deny-term again (both in the test).

### B-200 — `set_orch.project_registry` hard-codes the registry at `Path.home()/.config/set-core/projects.json`, so `set-project archive|unarchive|prune` ignore `SET_CONFIG_DIR` / `SET_CORE_REGISTRY` while every other reader honours them
- **state:** closed (this commit) — `project_registry.default_registry_file()` resolves through `registry_path` at call time; a re-pointed `PROJECTS_FILE` still wins, so the prune/archive tests that sandbox by patching it never reach the real registry. `tests/unit/test_project_registry_env.py` 3 cases, 2 red on the reverted source. Same class as B-175.
- **reported:** 2026-11-23 by this session, sandbox-testing `fleet-era-consolidation` 3.3.
- **measured:** with `SET_CONFIG_DIR=<tmp>` holding a registry with entry `x`, `set-project roles` found `x` (it uses `registry_path`) while `set-project archive x` answered `Not found in the registry: x` and wrote nothing; `lib/set_orch/project_registry.py:22` is `PROJECTS_FILE = Path.home() / ".config" / "set-core" / "projects.json"`. With `HOME=<tmp>` as well, both agree.
- **fail direction:** a sandbox or a test that sets only `SET_CONFIG_DIR` runs `archive`/`prune` against the REAL registry — here it refused (unknown name), but a name present in both would have been archived for real.
- **fixed when:** `project_registry` resolves its file through `registry_path`, and an archive with only `SET_CONFIG_DIR` set changes the sandbox registry and leaves the real one byte-identical.

### B-199 — the skills set-core deploys one level deeper (`.claude/skills/set/<name>/SKILL.md`: `set:kb`, `set:wave-board`, `glm`, `set:blueprint`, …) are not discovered by Claude Code, so they reach no session in any project
- **state:** open — found while scoping stage 2 of `fleet-era-consolidation`; that change retires the orchestration ones, this entry covers the three that are meant to be used.
- **reported:** 2026-11-23 by this session.
- **measured:** the skill list injected into this set-core session holds `set` (the top-level `.claude/skills/set/SKILL.md`) and the `set:*` entries that come from `.claude/commands/set/*.md`, but no `set:kb`, `set:wave-board` or `glm`, whose only source is a nested `SKILL.md`. Across 12 621 transcripts of the last 30 days, `"skill":"set:kb"`, `"skill":"set:wave-board"` and `"skill":"glm"` occur 0 times, while the CLIs they teach were called 1768 (`set-kb`) and 2400 (`set-wave-board`) times — the knowledge reaches agents through rules and memory, not through these skills.
- **fail direction:** silent absence — the deploy reports the files as deployed and `_deploy_kb` checks the nested source exists, so everything looks wired while no session can load it.
- **fixed when:** each of the three is deployed where Claude Code discovers it (`.claude/skills/<name>/SKILL.md`, a flat directory), and a fresh session in a consumer lists it.

### B-198 — the fleet asks `git worktree list` about a worktree whose directory is gone on every poll, and logs each `FileNotFoundError` as a WARNING (~98k lines a day)
- **state:** closed 2026-11-23 in the commit that adds this line: `_worktree_porcelain` answers an empty listing at debug level when the directory does not exist; `test_a_missing_directory_is_a_quiet_empty_answer` fails with the check removed (mutation run, restore verified with `cmp`). set-web restarted on it.
- **reported:** 2026-11-23 by the usage-audit agent ("98k warnings a week"); re-measured by this session as a DAY.
- **measured:** `journalctl --user -u set-web --since -1d | grep -c WARNING` → 98776; grouped, the top three were `set_orch.api.helpers: worktree list failed for <deleted scratchpad>/wt-…: FileNotFoundError` (35912 + 26934 + 17956). `subprocess.run(cwd=<missing dir>)` raises `FileNotFoundError`, which the helper logged at WARNING; the non-zero-exit branch had already been moved to debug for the same reason (B-139).
- **fail direction:** noise that buries signal — every real WARNING in set-web's journal sat among ~68 identical lines a minute.
- **fixed when:** a missing directory yields an empty listing with no WARNING, and the day count of that line in set-web's journal drops to zero after a restart.

### B-197 — in a consumer whose `core.hooksPath` is RELATIVE (e.g. `.husky/_`), every git worktree resolves it inside itself, gets only the hooks git-lfs writes there, and the whole pre-commit/pre-push gate chain silently does not run
- **state:** open — consumer-side config, but set-core creates worktrees in consumers (orchestration, `/set:new`, agent isolation), so every unit of work done there pushes past the consumer's gates.
- **reported:** 2026-11-23 by this session, pushing a gate fix from a fresh worktree of a consumer: the push printed only LFS and remote lines.
- **measured:** `git config --show-origin core.hooksPath` → `file:.git/config .husky/_`. In the worktree, `.husky/_/` was untracked and held exactly `post-checkout post-commit post-merge pre-push`, created at `worktree add` time; its `pre-push` is git-lfs's (`git lfs pre-push "$@"`), not husky's wrapper (`. "$(dirname "$0")/h"`), which lives only in the main checkout's `.husky/_/`. No `pre-commit` existed in the worktree. The main checkout's chain (`.husky/pre-push` → `pnpm exec lefthook run pre-push`) never ran.
- **fail direction:** OPEN, and silent — the hook that runs succeeds, so the push looks gated. Same family as the 2026-07-24 worktree hook-wiring defect in CLAUDE.md: a hook that cannot run does not error, it stops enforcing.
- **fixed when:** a worktree set-core creates in such a consumer runs the main checkout's gate chain on commit and push (e.g. an absolute per-worktree `core.hooksPath` via `git config --worktree`, or refusing to create the worktree), and `set-doctor` names a consumer with a relative `core.hooksPath` that has worktrees.

### B-196 — the fleet offers `sonnet-5-5` from the catalogue, but the agent owner that launches it runs code older than the name map, so the session starts on a model name the CLI rejects
- **state:** open — the fix is a restart of `set-agent-owner`, which ends every agent it holds (13 on 2026-11-23); it waits for a moment the owner chooses.
- **reported:** 2026-11-23 by this session: a fleet start with `{"provider":"anthropic","model":"sonnet-5-5"}` opened a session that answered `There's an issue with the selected model (sonnet-5-5). It may not exist or you may not have access to it.`
- **measured:** `GET /api/fleet/providers` lists `sonnet-5-5` (set-web's code); `DEFAULT_MODEL_IDS["sonnet-5-5"] = "claude-sonnet-5-5"` was added in `677ad872` (2026-11-22 19:35); the owner pid 20374 started `Thu Nov 19 08:49:18 2026` (`ps -o lstart=`), so it resolves names with the earlier map, which has no `sonnet-5-5` entry and passed the name through. The same age means the plain `sonnet` alias it resolves is the pre-B-191 one. Same class as B-192: a shipped commit is not a running system.
- **fail direction:** the catalogue offered a choice the launcher could not honour — the session starts, then sits on an error screen; `sonnet` silently starts an older model than its name says today.
- **fixed when:** after an owner restart, a fleet start with `sonnet-5-5` reaches a working prompt and the session reports `claude-sonnet-5-5`; better, set-web refuses (or the owner reports) a catalogue name the running owner cannot translate.

### B-195 — `set-project init --dry-run` plans `Would scaffold project-knowledge.yaml`, which the real run never does
- **state:** closed 2026-11-23 in the commit that adds this line: the dry-run now prints the same "missing — init does not create it" line as the real run.
- **reported:** 2026-11-23 by this session, aggregating 48 dry-runs (the line appeared in all 48).
- **measured:** `bin/set-project` `_scaffold_knowledge`-path: under `DRY_RUN` it printed `Would scaffold`, otherwise only `project-knowledge.yaml missing — run 'set-project init-knowledge'` and wrote nothing.
- **fail direction:** the plan over-reports writes — harmless on disk, but a plan that claims writes the run does not make teaches its reader to skim it.
- **fixed when:** the dry-run and the real run print the same statement for a missing `project-knowledge.yaml`.

### B-194 — `set-project init` compares the registered path and the git root as strings, so a project registered through a symlink cannot be redeployed, and a no-deploy entry registered that way does not stop `init`
- **state:** closed 2026-11-23 in the commit that adds this line (`git log -S'B-194' -- bin/set-common.sh`). `same_dir` (realpath on both sides) replaces the three string compares; `no_deploy_entry_for` replaces the jq path match. Three new tests in `tests/unit/test_set_project_register.py`, each red with its string compare put back (mutation run, restore verified with `cmp`). The real project's dry-run now ends rc=0 with `already registered. Updating set-core deployment...`. Same commit: the file's `untouched` helper allowed nothing under `.claude/`, which `863a7a18` (relay hooks wired machine-locally on `register`, owner-asked) made false — two tests were red on clean HEAD; it now allows exactly `.claude/settings.local.json`, still requiring an empty `git status --porcelain`.
- **reported:** 2026-11-23 by this session, while dry-running `set-project init` across the 48 projects `set-doctor` reports as behind.
- **measured:** one of the 48 dry-runs ended `Error: Project name '<p>' is already used for: <home>/code2/<p>`, rc=1 — the same directory it was run in. `ls -la` shows `<home>/code2/<p> -> /data/code2/<p>`; inside it `git rev-parse --show-toplevel` and `git worktree list` print `/data/code2/<p>`, the registry holds the symlink path. `bin/set-project` compares `existing_path == git_root` as strings (init), `root == existing` (register), and selects the no-deploy entry with jq `.value.path == $p`.
- **fail direction:** two. The name check fails closed (the project silently stays behind; `set-doctor` keeps warning `deploy` with a fix that cannot work). The no-deploy guard fails OPEN: a data repository registered with `set-project register` at a symlink path is not matched by `init` run inside it, so set-core's files are written into a repository that was registered precisely to keep them out.
- **fixed when:** a unit test holds that `init --dry-run` inside a repository registered at a symlink path proceeds under the registered name, that `init` refuses a no-deploy repository registered at a symlink path, and that `register` through the other spelling is idempotent — each red with the string comparison put back.

### B-193 — `set-doctor` reports a project that is off the bus while a live session burns tokens there as one `warn` among ~90, so nobody acts on it
- **state:** fixed in the working tree by change `doctor-module-contract` (commit sha recorded at archive). Measured 2026-11-23: a live seat without `session-start` or `watch-guard` is now a `fail` naming the seat, and the 21 stripped run directories fold into one `stale` warn. A real run went from `21 fail, 90 warn` to `5 fail`, those five being exactly the live unguarded projects. The missing hooks were then installed fleet-wide, and `sac doctor` shows no live seat without a guard hook.
- **reported:** 2026-11-23 by the user, pasting a session that re-armed a 30-minute `Monitor` five times in two hours with *„itt ég el az ilyen sessionökben mert a busz figyelés nem működik jól"*; the user's direction: *„ez a set doctor része kell legyen"*.
- **measured:** `sac doctor --project <it>`: `hooks: session-start=— stop=— heartbeat=— watch-guard=—`, `live: <seat>`, `OFF the bus`. With no `session-start` hook the session never got the `sac wait --once` instruction, and with no `watch-guard` nothing declined its hand-written `Monitor` (26 `Monitor` calls in its transcript, each expiry a wake at ~230k context). `set-doctor` already saw it: `WARN bus not on the agent bus (no sac hooks)`, but in a run that ends `21 fail, 90 warn` (48 `deploy` warns, 34 `bus` warns, 21 `path` fails: registered run directories stripped to a `.set` folder — `is not a git repository`, which `set-project prune` does not handle; first written here as "deleted", corrected the same day by reading the detail), and the line does not say a session is live there. A second gap: `watch-guard=—` on seven projects that do have the other hooks, which `set-doctor` does not single out.
- **fail direction:** silence wearing a report — the check ran and printed the right fact, at a severity and in a crowd that guarantees it is not read, and without the one fact (a live session) that makes it urgent.
- **fixed when:** a project with a live seat and no `session-start` or no `watch-guard` hook is a `fail` naming the live seat, and stale registry entries no longer outnumber real findings in the summary.

### B-182 — the question relay reports `ready` while a registered project's sessions bypass it, and nothing marks that project
- **state:** closed (`ad45b0d7`, OpenSpec `2026-11-17-relay-unwired-projects`) — after a rebuild and a set-web restart, `GET /api/fleet/question-relay` carries `unwired` with 3 registered projects, and the closed header shows an amber 3 beside the switch, looked at in the browser. The project from the report was wired the same evening (two additive hook entries in its own repo, committed there, not pushed). The per-agent marker in the fixed-when line was dropped: the header list names the project, at the place the reader looks while the relay is on.
- **reported:** 2026-11-17 by the user (*„ez miért nem ment ki értesítésben?”*), with a screenshot of a session's AskUserQuestion picker shown only in its terminal while the relay was on.
- **measured:** `GET /api/fleet/question-relay` → `{"enabled":true,…,"ready":true}`. `relay.log` has no `handed over` line for that session. Its project's `.claude/settings.json` carries neither `set-hook-question-relay` (PreToolUse, matcher `AskUserQuestion`) nor `set-hook-wait-detect` (Stop) — nor any other set-core base hook: the project keeps a hand-authored hook chain, and `set-deploy-hooks` has never merged into it. A scan of every registered project's `settings.json` found 47 with both relay hooks and exactly 1 with neither.
- **fail direction:** silent, in the reassuring direction. The switch is on and says ready; the user is away and trusts the phone; the question waits in a terminal nobody is looking at. `readiness()` measures this machine's config only, never whether the hook reaches the session asking.
- **fixed when:** the relay's readiness (API and the header control) lists the registered projects whose settings lack either hook, and the fleet marks an agent in such a project as "not relayed" — checked by a test over a temp registry with one project missing the hook, and by looking at the header with the relay on.

### B-181 — the dashboard API serves uncompressed JSON, and `/api/fleet/agents` (~200 KB) is polled every ~5 s per open tab
- **state:** closed (`e89c6b98`) — after `systemctl --user restart set-web` (19:14:08), the same `curl` shows `content-encoding: gzip` and 17 825 bytes on the wire; in the browser one `fleet/agents` poll is 18 KB on the wire for 154 KB decoded. `tests/unit/test_server_gzip.py` fails without the middleware (stash-and-rerun: 1 failed, 3 passed).
- **reported:** 2026-11-17 by this session, while attributing a periodic upload spike the user saw in the system monitor.
- **measured:** `curl -H 'Accept-Encoding: gzip, br' -D - http://localhost:7400/api/fleet/agents` returns 199 048 bytes with no `content-encoding`; the same body through `gzip -c` is 18 889 bytes (10.5×). No `GZipMiddleware` in `lib/set_orch`. Per-socket `ss -tinp` deltas over 20 s: the dashboard server sent **39.3 KiB/s** to one remote tab over the tailnet — the single largest outbound flow on the host, matching one `fleet/agents` body per ~5 s.
- **fail direction:** silent, cost-only — every open dashboard tab, local or remote, costs ~40 KiB/s of steady upload and the server re-serialises 200 KB per poll (the endpoint takes ~0.9 s).
- **fixed when:** the same `curl` shows `content-encoding: gzip` (or br) and a transfer under 25 KB, and the 20 s `ss` measurement with one remote tab open shows the server's outbound flow under 10 KiB/s.

### B-180 — the fleet screen fetches each checkout's file listing ~20 times on load instead of once
- **state:** closed (`f1d53123`, dist `39a5683f`) — the same 30 s measurement on a fresh load of the rebuilt bundle: **8 requests for 8 roots, at most 1 per root, 0.26 MB**. `web/tests/unit/useFileListings.test.tsx` goes red when the in-flight guard is removed.
- **reported:** 2026-11-17 by this session, while investigating a Chrome memory spike the user attributed to the dashboard tab.
- **measured:** fresh tab on the dashboard, `performance.setResourceTimingBufferSize(5000)`, then resource entries after 30 s: **93 requests to `/api/fleet/files?root=…` over 8 roots, ~26 MB transferred**; the two largest listings (~460 KB each) were fetched 22 times each, a third 23 times. The storm stops on its own at ~31 s (96 total at 77 s, 1 after 31 s). JS heap stayed 15–21 MB throughout, so it is a request/parse storm, not a heap leak. The endpoint itself answers in ~0.16 s.
- **suspected mechanism (not yet proven):** the effect at `web/src/pages/Fleet.tsx:2944` depends on `knownFiles` and `listingRoots`, and its cleanup sets `dead = true` for EVERY in-flight fetch. Each arriving listing updates `knownFiles`, which re-runs the effect and discards the replies still in flight, which are then fetched again; `listingRoots` re-memoising on every fleet poll (`active` changes) would do the same.
- **fail direction:** silent, cost-only. Nothing breaks on screen; the load is CPU, network and GC churn in the browser and on the server, and it recurs whenever the root set changes (a terminal opened, a project switched).
- **fixed when:** the same 30 s measurement on a fresh load shows exactly one `/api/fleet/files` request per root, and a unit test holds that a second listing arriving does not cancel or re-request the first.

### B-178 — `set-project init` run inside a worktree re-points the PROJECT's MCP registration at the worktree
- **state:** open
- **reported:** 2026-11-12 by this session, found by the new `set-doctor` on its first run.
- **measured:** in the Claude config (`~/.claude.json`), 6 registered projects carry a set-core MCP entry whose `CLAUDE_PROJECT_DIR` is one of their worktrees, not the project. set-core's own entry is one of them (`…/set-core-wt-liveproof`). The worktree path has NO key of its own: Claude keeps local-scope MCP servers under the repository's main path, so `cd <worktree> && claude mcp add set-core …` (`lib/project/deploy.sh` `_register_mcp_server`, called with the worktree as an extra path from `bin/set-project` around line 1073) overwrites the project's entry.
- **fail direction:** silent, and wrong data rather than an error. Every agent in the main checkout gets `kb_search`/`kb_get` against the worktree's tree, which is a stale branch, or a directory that no longer exists once the worktree is removed.
- **fixed when:** `set-project init` run in a worktree leaves the main path's entry pointing at the main path (a test over a temp `CLAUDE_CONFIG_DIR` and a real worktree), and `set-doctor` reports `mcp ok` for those 6 projects after a re-init.

### B-175 — Python config readers hard-code `~/.config/set-core` while the shell and `local_config` honour `SET_CONFIG_DIR` / `XDG_CONFIG_HOME`
- **renumbered:** B-168 → B-175 in the 2026-11-12 merge with github/main; upstream had already published B-168. Commits written before the merge cite B-168.
- **state:** open
- **reported:** 2026-11-08 by this session, in the second-developer audit the owner asked for (*"tudni kell a több fejlesztőt is kezelni … nem lehet csak erre a gépre személyre szabni"*).
- **measured:** `bin/set-common.sh:102` (`${XDG_CONFIG_HOME:-$HOME/.config}/set-core`) and `lib/set_orch/local_config.py:config_dir()` honour both variables. `Path.home()/".config"/"set-core"` is hard-coded in `lib/set_orch/project_registry.py:22`, `api/helpers.py:26`, `harvest.py:29`, `compare.py:575`, `watcher.py:352`, `recovery_cli.py:13`, `config.py`, `providers/config.py`, `providers/legacy.py`, `registry_prune.py`, `lib/set_router/__init__.py:19` (SET_CONFIG_DIR only), `bin/set-leakscan:89`, `bin/set-wave-board`, `bin/set-usage`, `bin/set-glm` and `mcp-server/set_mcp_server.py`. In a sandbox with an empty HOME and no XDG variables, every tool ran; the split only shows on a machine that sets `XDG_CONFIG_HOME`.
- **fail direction:** silent. `set-project init` writes the registry under `$XDG_CONFIG_HOME`, the dashboard, watcher, harvest and leakscan read `~/.config` and see an empty registry. Most of them fail open to empty, so a second developer sees no projects and no error.
- **fixed when:** every reader resolves through `set_orch.local_config.config_dir()` (bash: `get_config_dir`), and a test with `XDG_CONFIG_HOME` set finds a project registered by `set-project init` in the dashboard API and in `set-leakscan --list-patterns`.

### B-176 — the dashboard port 7400 is hard-coded where `set-web-install --port` cannot reach
- **renumbered:** B-169 → B-176 in the 2026-11-12 merge with github/main; upstream had already published B-169. Commits written before the merge cite B-169.
- **state:** open
- **reported:** 2026-11-08 by this session, second-developer audit.
- **measured:** `.claude/commands/set/start.md:36,73,89,92` and `sentinel.md:19` (deployed into consumers), `bin/set-restart-services:13,28,30`, `lib/set_orch/fleet/idle_close.py:42`. `bin/set-now:23` and `bin/set-project:1080` already read `${SET_MANAGER_URL:-…}`.
- **fail direction:** a second developer who installs on another port gets agents and timers that talk to nothing, or to a different service on 7400.
- **fixed when:** a grep for a literal `7400` outside the defaults of `SET_MANAGER_URL` / the installer returns only those defaults.

### B-177 — the Chrome session scan reads only Google Chrome's profile directory
- **renumbered:** B-170 → B-177 in the 2026-11-12 merge with github/main; upstream had already published B-170. Commits written before the merge cite B-170.
- **state:** open
- **reported:** 2026-11-08 by this session, second-developer audit.
- **measured:** `lib/set_orch/usage/chrome_scan.py:51`, `Path.home() / ".config" / "google-chrome"`.
- **fail direction:** silent. Chromium, Brave or a snap/flatpak Chrome yields zero claude.ai sessions and no error; the usage strip then reads as "nothing to measure".
- **fixed when:** the scan probes the known Chromium-family profile roots plus a `local_config` override, and says which root it read when it finds none.

### B-171 — `find_python` prefers its fixed probe list over the activated environment
- **state:** open
- **reported:** 2026-11-08 by this session, second-developer audit.
- **measured:** `bin/set-common.sh:545` tries `/usr/bin/python3` and `$HOME/miniconda3/bin/python` before `PATH`. It is consistent with `install.sh`, which installs into the same python, so it does not break a fresh install.
- **fail direction:** a developer whose set-core dependencies live in an activated venv gets the system python and an ImportError.
- **fixed when:** a `SET_PYTHON` override exists and wins, documented in START.md.

### B-174 — `test_fleet_owner.py` hangs at 0 % CPU when run together with the other `tests/unit/test_fleet_*.py` files, and passes alone
- **renumbered:** B-167 → B-174 in the 2026-11-12 merge with github/main; upstream had already published B-167. Commits written before the merge cite B-167.
- **state:** open
- **reported:** 2026-10-29 by a subagent of this session, while running the fleet suite as a regression check for `fleet-waiting-on-you` (commit `ee0f0a7f`).
- **measured:** `pytest tests/unit/test_fleet_*.py` stalls inside `test_fleet_owner.py` at 0 % CPU until an outer 500 s timeout kills it; `pytest tests/unit/test_fleet_owner.py` alone passes. It hangs the same way with the new `test_fleet_waiting.py` excluded, so it predates that change. Same run without `test_fleet_owner.py`: 1027 passed, 2 failed (`test_fleet_api.py::test_a_rename_carries_the_record_and_the_layout`, `test_fleet_discovery.py::test_a_recorded_origin_outranks_ancestry_and_says_which_it_is`), both failing with the new files stashed too.
- **fail direction:** a combined run never reaches the files after it, so a regression check over the fleet suite silently covers less than it claims — the files behind the hang are not run, not failed.
- **fixed when:** the combined `pytest tests/unit/test_fleet_*.py` finishes under a per-test timeout, with `test_fleet_owner.py` reporting the same result it reports alone.

### B-173 — a project registered through a symlink splits into two fleet entries, and the selected one says "no running agent" while its agents run in the other
- **renumbered:** B-166 → B-173 in the 2026-11-12 merge with github/main; upstream had already published B-166. Commits written before the merge cite B-166.
- **state:** CLOSED 2026-10-28 — this commit (`discover_projects` keys the union by `os.path.realpath`, keeps the first source's spelling as the displayed root).
- **reported:** 2026-10-28 by the user, a fleet screenshot: the sidebar group showed 3 sessions, the right-hand pane said *"Discovery found no running agent in this project."* The project's checkout had been moved to another disk and replaced by a symlink.
- **measured:** `curl -s localhost:7400/api/fleet/agents | jq` returned TWO projects with one name: root = the registered symlink path, `sources: ["registry"]`, 0 agents; and root = the resolved path, `sources: ["process"]`, 3 agents. The sessions' `/proc/<pid>/cwd` and `~/.claude/sessions/<pid>.json` `cwd` both hold the resolved path, so their git root does too. `discover_projects` (`lib/set_orch/fleet/discovery.py`) keyed `by_root` by the literal string. The other path checks on this screen (`_known_roots`, `_start_location_verdict`, `_servable_checkouts`, `fleet/restore.py`) already resolve, so the union was the only one that did not. Of the registered projects, exactly one is a symlink today; 18 moved worktrees are symlinks too, but they resolve through git's common dir to an unmoved root.
- **fail direction:** false absence — running agents shown as none, for exactly the projects that were moved.
- **fixed when:** `tests/unit/test_fleet_discovery.py::test_a_project_registered_through_a_symlink_is_one_entry_with_its_agents` passes (measured: fails with the fix stashed, passes with it), and the live API returns one entry with `sources: ["registry", "process"]` and its 3 agents (measured after `systemctl --user restart set-web`).

### B-170 — `set-project init --dry-run` writes the project into the registry
- **renumbered:** B-163 → B-170 in the 2026-10-27 merge with github/main; upstream had already published B-163. Commits and code comments written before the merge cite B-163; the code comments were updated in the merge.
- **state:** open
- **reported:** 2026-10-23 by this session, while registering a consumer for the fleet
- **measured:** `set-project init --dry-run` on an unregistered repo printed `Project '<name>' registered`, and `~/.config/set-core/projects.json` then held the entry with a fresh `addedAt`. The registry write in `cmd_init` (`bin/set-project`, the `jq … '.projects[$name] = …'` branch after "Add project to registry", plus the `.default` write after it) has no `DRY_RUN` check. Everything after it (deploy, manager POST) does check.
- **fail direction:** the preview mutates. "Dry-run first and read the plan" is the documented safe procedure, and on a new project it already changes state: the project shows up on the dashboard, and the `.default` write can take over the default.
- **fixed when:** a dry run on an unregistered repo leaves `projects.json` byte-identical and prints `Would register '<name>'`. A unit or shell test over a temp `CONFIG_FILE` should be red on the current source.
- **wider than first written (2026-11-06, this session):** the dry run also writes the **tree**, not only the registry. On an empty repo (only `.git/`, no commits) `set-project init --dry-run` printed `OpenSpec structure created` / `Initialized OpenSpec`, and `ls -la` straight afterwards showed new `.claude/` and `openspec/` directories. So the OpenSpec-init step lacks the `DRY_RUN` guard too. **fixed when** also: the same dry run leaves the target tree's file list unchanged (`find <repo> -not -path '*/.git/*' | sort` identical before and after).

### B-169 — `⚠ stage? (join-failed)` fires for every agent not working a change, because "the project has nothing in flight" is measured as "no un-archived change directory exists"
- **renumbered:** B-162 → B-169 in the 2026-10-27 merge with github/main; upstream had already published B-162. Commits and code comments written before the merge cite B-162; the code comments were updated in the merge.
- **state:** closed (`afcfab6f`, change `fleet-stage-idle-agent`) — after the fix and a service restart, `GET /api/fleet/agents` gave 3 × `nothing-started` and 1 × `no-position` (an agent naming a change with no artifacts, a different honest gap), 0 × `join-failed`; seen in the browser: the idle session's row shows the quiet `—`. The 3 positive `TestIdleAgent` tests fail on the unfixed source.
- **reported:** 2026-10-15 by this session, while answering the user's question about what the `⚠ stage?` badge means on the fleet panel
- **measured:** `GET /api/fleet/agents` on :7400 returned `state: gap, reason: join-failed` for **all four** live agents across two projects; none had a resolved stage. The derived path (`lib/set_orch/fleet/stage.py`, `resolve_stage`) picks `join-failed` over `nothing-started` when `has_active_changes()` is true, and that function is true if ANY non-archive directory sits under `openspec/changes/`. Counted the same day: 70 such directories in this repo and 41 in the other project. So `nothing-started` cannot be reached in either project, and an agent doing work outside any OpenSpec change (this session, answering a question, with no `/opsx:` invocation in its transcript) is shown with the amber "could not be matched to its own change" marker.
- **fail direction:** an alarm about nothing. Every row is amber, so the marker no longer means anything, and a real join failure looks exactly like the rest.
- **fixed when:** an agent with no running work-cycle record and no change invocation in its transcript renders the quiet `—` even in a project with un-archived changes, while one that IS working a change it cannot be joined to still renders `join-failed`. The check is a `resolve_stage` unit test over a tree with one stale change directory and a transcript without an invocation, red on the current source, plus a look at the fleet panel.

### B-168 — an open AskUserQuestion is unmarked on the project column for its first 15 seconds, and looks like a finished turn after that
- **renumbered:** B-161 → B-168 in the 2026-10-27 merge with github/main; upstream had already published B-161. Commits and code comments written before the merge cite B-161; the code comments were updated in the merge.
- **state:** closed (`7011be1b`)
- **reported:** 2026-10-10 by the user, with a screenshot: the tile header said `asking you · AskUserQuestion 7s`, the left panel showed nothing distinct
- **measured:** `GET /api/fleet/agents` carried the agent correctly (`state: asking`, `attention: prompt`, `tool: AskUserQuestion`). The row's only marker was the input-wait counter, which is deliberately unmarked under 15 s (`escalationTone` → `plain`) and amber afterwards — the same rendering as an agent whose turn merely ended. Verified narrower than "no representation": a grey `1 7s` counter was there; nothing said *question*.
- **fail direction:** calm — a request addressed to the reader rendered like a finished turn.
- **fixed when:** a live question shows a sky `?n` chip and (below amber/red) a sky row/group tint from its first second; parked questions excluded. Tests in `web/tests/unit/fleetInputAttentionSurface.test.tsx` (`B-168` describe) — the three positive cases fail on the reverted source. Seen live 2026-10-10 on a 4-minute question (sky `?1` + red row); the sub-15 s sky tint was not on screen to look at.

### B-167 — the tab title's green "ready" circle fires for a WORKING agent and almost never for a finished one
- **renumbered:** B-160 → B-167 in the 2026-10-27 merge with github/main; upstream had already published B-160. Commits and code comments written before the merge cite B-160; the code comments were updated in the merge.
- **renumbered:** B-157 → B-160 in the 2026-10-09 merge with origin; the other machine had already published B-157. Commit `9bb4594f` cites B-157.
- **state:** closed (`8d2cd662`) — ⚠️ now counts `prompt` only, 🟢 counts `input` with its own number; seen live 2026-10-10 as `🟢 SET (3)` with three finished agents and no question
- **reported:** 2026-10-07 by this session, from code reading while answering the user's question of how the fleet screen shows that an agent is ready
- **measured (code reading only, not yet seen in a browser):** `FleetProjectColumn.tsx:1129` passes `totals.quiet` as `ready` to `tabTitle` (`fleetTabBadge.ts:57`), which renders `🟢` only when `needsPerson` (= `input + prompt`) is 0. `tally` (`fleetAttention.ts`) counts `quiet` on `state === 'quiet'` whatever the attention class is. So a finished agent (`quiet` + attention `input`) always raises `⚠️` instead, and `🟢` survives only for `quiet` agents whose attention is `working` (the loop is running and the log flushed between calls; see `Fleet.tsx` StateLine) or `unmeasured` (headless).
- **fail direction:** a false value in the acting direction. The title says "something finished, come read it" about a session that is still running, and it never says it about one that actually finished.
- **fixed when:** a unit test over `tally` + `tabTitle` asserts that one `quiet`/`working` agent gives the plain title, and that one fresh `quiet`/`input` agent gives whatever the agreed "ready" signal is, red on the unfixed source (stash-and-rerun), plus a browser look at the title.

### B-166 — a machine's Anthropic model catalogue is frozen at migration, so a model the framework ships never reaches the start dialog
- **renumbered:** B-159 → B-166 in the 2026-10-27 merge with github/main; upstream had already published B-159. Commits and code comments written before the merge cite B-159; the code comments were updated in the merge.
- **renumbered:** B-156 → B-159 in the 2026-10-09 merge with origin; the other machine had already published B-156. Commits `0a5c3fb1` and `0db5ba41` cite B-156; the code comments were updated to B-159 in the merge.
- **state:** OPEN, now DETECTED — worked around on one machine 2026-09-29 by extending its `providers.json` by hand. Change `upstream-model-watch` reports the gap (`set-providers upstream`, and the start dialog) but does not close it: the user chose advice over automatic update.
- **reported:** 2026-09-29 by the user: "Start an agent here" offered no Opus 5.5, and asked whether the list could follow new models on its own.
- **measured:** the dialog's model list is `/api/fleet/providers` → `resolver.catalogue()` → `providers.json`'s `providers.anthropic.models`, read per request. `migrate.build()` (`lib/set_orch/providers/migrate.py`) copies `ANTHROPIC_MODEL_NAMES` into that file ONCE. `108366ae` added `opus-5-5`/`opus-5-5-1m` to `ANTHROPIC_MODEL_NAMES` and `DEFAULT_MODEL_IDS`; this machine's file still listed 10 names and was missing `opus-4-8`, `opus-5`, `opus-5-1m`, `opus-5-5`, `opus-5-5-1m`. After appending them, the endpoint returned 15 and the dialog, checked in the browser, offered `opus-5-5` → `anthropic · opus-5-5 (this start)`.
- **fail direction:** a false absence. Nothing warns, and the framework already accepts and translates the missing names.
- **not available as a fix, measured:** a live list from Anthropic's models endpoint needs an API key. This machine has none (`ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` unset); it only has the agent CLI's own subscription login, and reading that credential would borrow another tool's token.
- **fixed when:** a name added to `ANTHROPIC_MODEL_NAMES` appears in the start dialog of a machine whose `providers.json` predates it, with no hand edit. Held by a test that loads a file listing the old 10 names and asserts that the catalogue contains the shipped names. (Open design question: whether a machine can deliberately hide a shipped name, e.g. with an `exclude` list, since a plain union makes removal impossible.) This is a contract change to the provider catalogue, so it goes through OpenSpec.

### B-165 — wave boards go stale because nothing prompts the agent's own status report; the Stop hook only prompts the push
- **state:** CLOSED 2026-10-20 — `3528bf10`, change `openspec/changes/wave-board-staleness` (the user chose options 1 and 2; option 3, more evidence types such as a release tag, is not done).
- **reported:** 2026-10-20 by the user, a screenshot of the fleet's "Wave boards" popover with the words *"nem updatelte a boardok statuszat"*. Every board showed an age between 32 h and 292 h.
- **measured (2026-10-20, read-only, by importing `evaluate()` from `bin/set-wave-board` over every registered project's job files):**
  - **The reader is not the fault.** `/api/fleet/waveboards` matches the job files byte for byte, and the job files' mtimes match the ages shown.
  - **Sync is at a fixed point on every board:** evaluating every item's evidence now would move 0 items, so the Stop hook's `sync` runs and correctly changes nothing.
  - **Where the 168 unfinished items across 8 boards sit:** 70 have **no evidence** (moved only by `set-wave-board set`), 43 have evidence with no verdict, 54 have a verdict that the item already reflects or that a sticky status overrides, and 1 is `blocked` while its evidence says `done` (blocked is sticky by design).
  - **The no-verdict items are mostly honest:** for 42 of the 43, the change, path or commit they name exists nowhere — no branch, no worktree, no archive. One names a change for which only a similarly named one exists, possibly a rename the evidence path never followed.
  - **Real work was not reflected:** 1 to 438 commits landed in each repository since its board last moved. *Corrected while fixing:* that range was counted with `git rev-list --all`; counted on `HEAD`, which is the branch the board and its evidence describe, it is 0 to 141. Two of those boards were in fact current. One board tracks a release whose tag was cut the day after the board last changed, and it still shows 3 open items and 2 blocked.
  - **The hook never asks for a status report.** `bin/set-hook-waveboard` blocks the Stop only when `push_needed` (payload hash ≠ last pushed). A board whose manual items are stale has an unchanged hash, so it never prompts.
- **fail direction:** silent and calm-looking. A stale board reads as "this wave is still in progress", and the blocked counts on the fleet chip are stale with it.
- **fixed when:** a board with open items only an agent can move, and at least 3 commits on HEAD since its last change, makes the Stop hook ask its agent for a review, and shows as stale on the fleet chip and row.
- **CLOSED:**
  - **Tests and mutants:** every scenario of the change is tested, and each of 21 mutants is caught.
  - **The fix was observed working before the restart.** The hook is linked onto `PATH` from this checkout, so it went live as soon as the file was saved. In one project the reminder was given at 22:00:06 and its agent committed an updated board 21 s later. In another, the agent ran `reviewed` 13 s after its reminder.
  - **After the restart (22:07:17)**, `/api/fleet/waveboards` reports 6 of 9 boards stale, and the browser shows the amber count on the closed chip and the marker on the six rows.

### B-164 — the regression-baseline leak assertion reports every pytest module as a leak when the venv lives inside the checkout
- **state:** OPEN.
- **reported:** 2026-10-20 by this session, while running the `regression-baseline` skill for `fleet-latest-mode` 4.2.
- **measured:** the skill's `leakcheck.py` flags any loaded module whose file path contains `/set-core/` and does not start with the baseline root. This machine's venv is `<checkout>/.venv`, so `_pytest`, `pluggy` and the rest match: the run printed `BASELINE LEAK (376)` and set exit status 99, with the first 25 names all pytest's own. Only the first 25 are printed, so whether a real first-party leak hid among the 376 could not be read from the output; it was checked separately (`set_orch.__file__` and `set_project_web.__file__` resolved to the worktree, and its `set_orch` lacked the change under test).
- **fail direction:** loud, not silent — but a check that always fires is one people stop reading, which turns into the silent direction the assertion exists to close.
- **fixed when:** the assertion ignores modules loaded from the interpreter's own prefix (`sys.prefix` / `site-packages`) and still fires on a first-party module loaded from the working tree; proven by running it once with `PYTHONPATH` pointing at the working tree's `lib` (must fire) and once isolated (must report 0).

### B-163 — a media file activated in a fleet terminal is sent to the file view, and on a drive without Unix permissions refused by the desktop guard too
- **state:** CLOSED 2026-10-20 — `d62232ee`, change `openspec/changes/terminal-media-opens-on-desktop` (fixed and live-verified 2026-10-19, committed the next day; dist in `a79b7513`).
- **reported:** 2026-10-19 by the user, three screenshots: Ctrl+click on a rendered `.mp4` path opened the file view with "cannot be read: no such file", and its desktop button answered "this file carries an executable bit, and executables are not opened". The user's words: *"azt akarom hogy a terminalbol egyből nyiljon meg ne kelljen editor aztan ott szerencsetlenkedni"*.
- **measured:** a project registered at the account's home makes every path under it "inside a checkout" (`/api/fleet/agents` → `checkouts` holds the home), so `terminalTarget` routed the video to the file view; the media directory is a symlink out of that checkout, so `/api/fleet/files/content` answered 403. The drive is exFAT (`findmnt` → `exfat … fmask=0022`): **844 of 844 files read as executable**, so `desktop.py:refusal()` refused every file on it. Per-suffix measurement of what the desktop does with a 755 media-named ELF or shell script is in the change's `design.md` (D2).
- **fixed when:** a 755 `.mp4` is handed over on Linux, a link `clip.mp4` → a program is still refused, macOS still refuses; a media path inside a checkout routes to the desktop and `.ts` does not. All in tests, each mutant caught (4 of 4). Live: after the restart (15:19:04) a Ctrl+click on the reported path in a fleet terminal sent one `POST /api/desktop/open`, the journal logged `desktop_open: handed over`, and `mpv` started with the file (pid 197602).
- **seen while verifying, NOT proven with a real mouse:** a synthetic Ctrl+mousedown at the path's cell hit `.xterm-screen`, not a row, so the capture-phase steal (`FleetTerminal.tsx`, "CTRL+CLICK ON A CONFIRMED REFERENCE WINS") did not match; xterm's own link path did. If a real click on a tile whose agent holds the mouse also fails, this is the cause to check first.

### B-162 — the dashboard server logs at DEBUG into the journal, gigabytes a week on a full root disk
- **state:** CLOSED 2026-10-19 — fix `8d23c612`, measured on the restarted service (see CLOSED below).
- **reported:** 2026-10-14 by a peer session (the owner's copilot) over the bus, REQUEST to set-core: 91 % of `/var/log/syslog` lines, about 1.9 GB a week, root disk at 100 %. Read by set-core on 2026-10-19.
- **measured, verified by this session before it was entered (2026-10-19):** `lib/set_orch/cli.py:1442` and `lib/set_orch/server.py:120` call `logging.basicConfig(level=logging.DEBUG)` with no override, so the stderr handler that systemd feeds to the journal passes DEBUG. `journalctl --user -u set-web --since "-10 min" | wc -l` → **37 526 lines, 36 706 of them DEBUG**; the top two loggers, `set_orch.module_install` and `set_orch.fleet.capabilities`, 13 920 each. `/var/log/syslog.1` 3.2 GB, current 1.4 GB, `df -h /` 100 % (4.9 GB free). The report was narrower than the code: the size had grown since.
- **fail direction:** the machine, not the code — a full root disk stops every service on it, and the cause sits in a log nobody reads.
- **fixed when:** with no environment override, the stderr handler is at INFO and an orchestration run's `python.log` file handler stays at DEBUG; `SET_LOG_LEVEL=DEBUG` restores the old stderr level; an invalid value falls back to INFO with a warning. Tested, failing without the fix. Then measured on the restarted service: journal lines per 10 minutes, before and after.
- **CLOSED:** `lib/set_orch/log_setup.py` sets stderr to INFO (`SET_LOG_LEVEL` overrides) and keeps a run's `python.log` at DEBUG; `tests/unit/test_log_setup.py` drives the real CLI entry point in a subprocess, and 2 of its 6 tests fail with `cli.py`/`server.py` reverted to HEAD. Measured after `systemctl --user restart set-web` (13:02:38): `journalctl --user -u set-web -f` for about 2 minutes → **154 lines, 0 DEBUG**, against about 3 750 lines a minute before. **Left over, not a defect:** the remaining INFO lines are two poll loops (`set_orch.fleet.discovery` 84, `set_orch.issues.manager` 55 of the 154), about 75 a minute. Demote them to DEBUG if they ever matter.

### B-161 — a `protected` template file that the project never touched stops receiving updates as soon as the template changes
- **state:** OPEN. The fix changes a spec scenario, so it goes through OpenSpec rather than a direct commit (see "the fix is a contract change" below).
- **reported:** 2026-10-14 by a peer session in a consumer project, over the cross-session socket. It worked around the defect in a private module by switching the entry to `replace: true`.
- **measured, verified by this session against the code before it was entered:** `lib/set_orch/profile_deploy.py:563-567`. Under `force`, a `protected` entry whose destination exists is compared ONLY with the CURRENT template (`_file_matches_template(dst, src_path)`). The deploy ledger's recorded hash is never consulted, although `DeployLedger.decide` (`lib/set_orch/deploy_ledger.py:207`) implements exactly that rule. So an untouched copy of the PREVIOUS template version differs from the new one, and it is reported `Skipped (protected)`, which is indistinguishable from a project edit. The class docstring already admits it (`profile_deploy.py:46-48`: protected "cannot tell 'the project edited it' from 'the template moved on'").
- **what it contradicts:** the guide every consumer receives (`templates/core/rules/project-guide.md:7-10`): "a file whose hash still matches is treated as untouched and receives the update". It also contradicts the requirement sentence in `openspec/specs/project-init-deploy/spec.md:99` ("skipped if modified by the project"). But the scenario under that requirement (`:101-106`) specifies the code's behaviour ("differs from the template → SHALL NOT be overwritten"), so the spec contradicts itself.
- **reach in this repo's own templates:** most `protected` entries are also `once: true` and never reach this branch. Those NOT shielded by `once`, measured with a manifest walk: `modules/mobile/…/capacitor-nextjs/manifest.yaml` (`capacitor.config.ts`, `rules/capacitor-conventions.md`, `rules/native-bridge.md`, via the top-level `protected:` list) and `modules/example/…/starter/manifest.yaml` (`rules/dungeon-integrity.md`, `rules/contribution-guide.md`).
- **fail direction: the conservative one.** Nothing is overwritten that should not be, but framework fixes silently stop reaching projects that never edited the file. That is the "knowledge stops flowing" failure the `once`/ledger split was built to prevent.
- **the fix is a contract change, and it widens what a re-init WRITES into a consumer tree:** in the protected branch, a destination whose sha256 equals the ledger's recorded hash is untouched and gets the update. Skip only when it differs from BOTH the recorded hash and the template. A destination with no ledger record (it predates the ledger) keeps today's skip. The scenario in `project-init-deploy` needs a delta.
- **fixed when:** a test deploys a `protected` entry, changes the template, and re-deploys with `force=True`. The result is `overwritten`. With the destination hand-edited in between, it is still `Skipped (protected)`. With no ledger record, it is still skipped. The first test must fail on the current code.

### B-160 — the question relay holds agents while the user is AT the terminal, and wait detection adds seconds to every turn end
- **state:** OPEN — needs a presence rule, not a patch; the relay was switched off on this machine until it has one.
- **reported:** 2026-10-11 by the user, a screenshot of a session showing "running PreToolUse hook · 6m 31s" with their own typed "done" queued under it, and "belassult valami".
- **measured:** relay log, 15:40–16:37: 17 classifier runs, average 4.5 s, max 8.5 s, each one added to a turn end; 7 conversions; when switched off, four questions were held on the channel for 6, 23, 43 and 50 minutes while the user was at the desk. A message typed locally while the hook waits is queued, not delivered — the hook cannot see it.
- **fail direction:** work stops silently. The agent's terminal shows a running hook; the only sign anywhere is the fleet header's waiting count.
- **fixed when:** a session whose user typed into it recently (a measured threshold, from the transcript's last human prompt) is neither converted nor relayed, and a held question is released when the user returns — proven in a live session.

### B-159 — a relay waiting record outlives its hook when the hook is killed, so the fleet shows a question that waits nowhere
- **state:** CLOSED 2026-10-11 by the commit carrying this entry — the record names the hook pid; `list_waiting` removes a record whose hook is gone (`test_a_record_whose_hook_is_gone_is_dropped`, shown failing without the fix).
- **reported:** 2026-10-11 by this session, switching the relay off: three of four held questions released, the fourth (a consumer project's session) stayed in `GET /api/fleet/question-relay` with no `set-hook-question-relay` process alive (`pgrep -af` empty).
- **measured:** the hook clears its record in a `finally:`, which does not run when the process is killed (the session interrupted or closed). The record carried no pid, so nothing could tell a live wait from a dead one.
- **fail direction:** false value — the header counts a waiting question that no hook holds, and "answer here instead" on it does nothing.
- **fixed when:** the record names the hook's pid, and a record whose pid is gone is not listed (and is removed) — tested by a record with a dead pid.
### B-156 — a `file://` URL an agent prints is dead text, and while the agent's TUI holds the mouse every terminal link dies at click time
- **state:** CLOSED (2026-10-03, see the commit that carries this entry) — the entry stays; evidence below.
- **reported:** 2026-10-03 by the user with a screenshot of the fleet dock: opening a built page's `file://…` address "nem működik", copy-paste included; the consumer session's own printed answer blamed a missing DISPLAY in its shell.
- **measured (three layers, each in the running system):** (1) *recognition* — the token `file:///…/docs/html/allapot.html`, printed verbatim by the agent, produced no link at all: the recogniser filtered every token containing `://` in both routes, and the URL addon's regex matches only `http(s)`, so the token was not even underlined. (2) *server* — healthy: `POST /api/desktop/open` with `viewed: true` returned ok and the desktop browser's history gained the page at 11:46:33; without the flag the local-page refusal came back, exactly the B-153 contract. (3) *activation* — with the agent TUI's mouse tracking on (xterm's own `enable-mouse-events` class, read live), Ctrl+click produced zero requests: xterm 6 hands the event to the pty and never activates a link — plain paths die the same death on such tiles; with tracking off, activation is gated on xterm's internal hover state. The TUI's mode was measured in BOTH states twenty minutes apart, so the old behaviour was "works sometimes, says nothing when not".
- **fail direction:** silence — an underlined token (or a plain URL) that does nothing; the working route (file view → its desktop button) existed but nothing named it, and a DISPLAY diagnosis sent the reader chasing the wrong layer.
- **fixed when:** the URI spelling opens the same file the bare path opens, and Ctrl+click activates a confirmed reference in both mouse-tracking states, proven end-to-end against the running dashboard.
- **CLOSED:** `fileUriPath` (`web/src/lib/fleetFiles.ts`) translates a `file:` URI — local or localhost host only, percent-decoded, another host refused — into the path the bare form already names, so it reaches the same recogniser and the same guards (`desktop.py` rules on the PATH either way); `referenceAtColumn` re-asks the recogniser for one row and one column, and the terminal steals Ctrl+click on a confirmed reference in the capture phase (`FleetTerminal.tsx`), which is the "reachable while the agent holds the mouse" requirement of `terminal-file-links` implemented for real. Evidence: the unit suite holds both halves (77 tests; stash-and-rerun measured 4 failing without the lib change); the live end-to-end measured Ctrl+click → the file view opening `docs/html/allapot.html` → hand-over outcome `ok` → a new desktop-browser history visit at 12:56:33. The recognition half carries a spec delta in `terminal-file-uri-recognition`.

### B-155 — every project watcher watched its whole tree recursively, so a consumer build starved the dashboard's event loop
- **renumbered:** B-149 → B-155 in the 2026-09-24 merge with origin; the other machine had already published B-149. Commit messages written before the merge cite B-149.
- **state:** CLOSED (2026-09-24, see the commit that carries this entry) — the entry stays; evidence below.
- **reported:** 2026-09-24 by the user: the fleet screen would not take keystrokes, "annyira le van terhelve".
- **measured:** `set-web` (the `serve --port 7400` process) held 48 inotify instances, one per registered project, with **123 637 watches** in total; per-instance counts matched each project's directory count (`find -type d | wc -l`): 36 302 vs 36 838, 14 662 vs 14 657, 11 449 vs 11 448. Cause: `ProjectWatcher.watch` (`lib/set_orch/watcher.py`) passed the project root to `awatch`, which is recursive by default, while the handler only matches the state file and `orchestration.log` by name. The main thread held 24 min of CPU over 13 h and ran ~53 % of a core at idle over a 10 s sample; a consumer `next build` into a build-output dir (not in watchfiles' default ignore list) streamed its writes through the loop, and `LineagePaths` was rebuilt for every changed path (fixed separately on the other machine as B-146). Separately the process had 642 MB in swap, so the first request after idle took >10 s, the next 3.5 s, the third 2 ms.
- **fail direction:** latency only — no event was lost; the dashboard became unusable under a build in any registered project.
- **fixed when:** a watcher on a project with a deep tree adds a bounded number of inotify watches independent of tree depth, with a unit test that fails on the recursive watcher.
- **CLOSED:** `awatch(..., recursive=False)` over the state dir, the log dir, the root and the project-local orchestration dir; `rust_timeout`/`yield_on_timeout` wake the loop every `DIR_RECHECK_MS` to pick up a dir that appears later (what the recursive root watch used to cover); that wake does `is_dir` checks only, never `_refresh_paths`, which would spawn git on the loop every 5 s per project (B-146). `tests/unit/test_watcher_not_recursive.py`: the depth test measured **50** watches on the old watcher for a 40-deep tree (fails) and ≤4 on the new one; the late-dir test holds the pick-up half.

### B-154 — a terminal path to a file created after the terminal opened resolves against the project root, and the panel says "no such file"
- **renumbered:** B-148 → B-154 in the 2026-09-24 merge with origin; the other machine had already published B-148. Commit messages written before the merge cite B-148.
- **state:** CLOSED (2026-09-24, see the commit that carries this entry) — the entry stays; evidence below.
- **reported:** 2026-09-24 by the user, with a screenshot: ctrl-clicking a path in an agent's terminal opened the file panel on `<subdir-relative path> cannot be read: no such file`.
- **measured:** the file was on disk and tracked — the live `/api/fleet/files` listing carried it under a deeper directory, and a suffix lookup of the printed token matched it uniquely. Its birth time (`stat %w`) was minutes before the click, and the terminal's listing is fetched ONCE per checkout when a terminal opens (`Fleet.tsx`, the `knownFiles` effect skips any root already present). So the recogniser held a listing that predated the file, the suffix lookup found nothing, and `classify` fell through to the shape rule: `<root>/<token>` inside the checkout, unproven, opened as a file → 404.
- **fail direction:** a false absence. The panel stated a real file does not exist.
- **fixed when:** a ctrl-click on a target the terminal's listing does not vouch for re-reads that checkout's listing and resolves the token again before anything opens; a proven target costs no fetch; a unit test fails with the re-read disabled.
- **CLOSED:** `unprovenInBase` (`web/src/lib/fleetFiles.ts`) names the case; `FleetTerminal`'s `activate` re-fetches `/api/fleet/files` for the base checkout, re-runs `terminalTarget` on the fresh listing, and keeps it for later hovers. `web/tests/unit/fleetTerminalDesktopOpen.test.tsx` — "re-reads a STALE listing…" fails with the branch mutated off (`if (false && …)`) and passes restored; "asks for no listing when the one it has already proves the path" holds the no-fetch half. The page-level listing is still fetched once per checkout; only a missed click refreshes it, per terminal.

### B-153 — a docked panel's X undocks instead of closing, so closing a pinned panel takes two clicks
- **renumbered:** B-147 → B-153 in the 2026-09-24 merge with origin; the other machine had already published B-147. Commit messages written before the merge cite B-147.
- **state:** CLOSED (2026-09-23, `976e8ae7`) — the entry stays; evidence below.
- **reported:** 2026-09-23 by the user, dictated, on a file panel pinned to the right edge: *"if the panel already pinned to the right … then remove during the closing, just enter to normal mode, instead of closing, and have to click again to be closed"*
- **measured:** `web/src/components/FleetDockBand.tsx:166` (before the fix) rendered the band's only X as `label={`undock ${title}`} onClick={onUndock}`, and the four call sites in `web/src/pages/Fleet.tsx` passed `onUndock={() => dockPanel(band.kind, band.id, null)}` and nothing else. So the first click undocked the panel into the grid and left it open; the panel's own `close the file view` (`FleetFileView.tsx:950`) was the second click. Read live from the running dashboard: the docked band's first three buttons were `collapse files · …`, `undock files · …`, `put the files on the left …` — no close at all in the band chrome.
- **fail direction:** two controls, one glyph. Both X's are the UI's "make this go away" mark, so the first click reads as a close that failed rather than as a different act that succeeded — the reader clicks again and learns to distrust the control, which is the same class as a control that appears to do nothing.
- **fixed when:** one click on a pinned panel's X removes the band AND leaves no panel open in the grid, with a unit test that fails on the unfixed component.
- **CLOSED by `976e8ae7`:** the band's X closes when the panel has a close action (files, work cycle, board) and still means undock where nothing can close it (an agent band — asserted in both directions). Undocking stays on the panel's own dock controls. `web/tests/unit/fleetDockBand.test.tsx` fails with the branch removed and passes with it; looked at it in a real browser against the running dashboard — pinned right, one click, the band is gone and no file view is left in the grid.

### B-146 — the dashboard's file watcher resolved the state-file basename per CHANGED PATH, two git subprocesses each, on the event loop — so one build output in a watched root froze `set-web` for minutes while the process looked healthy
- **state:** closed (`cbbd7363`), verified live 2026-09-12 13:07 — the fixed process (PID 67010) received three large batches within 25 s, **6 259, 4 856 and 6 268 paths**, and `/api/fleet/owner` answered `200` in **1.4–16 ms** on every one of the six curls after each (one outlier at 136 ms); the same batch size cost **90 s** of dead loop on the old code two hours earlier. Not one stalled minute in the log since the restart (12:41 → 13:07). Probe: a 40-minute tail of `set-web.err` curling the endpoint six times, 2 s apart, after each `changes detected` line with N ≥ 1 000.
- **reported:** 2026-09-12 by the user — "set-web megint befagyott"
- **measured:** PID 562 (launchd `com.set-core.web`, up since 09-09 22:24) was alive, `*:7400` listening, 16 % CPU, and every HTTP request timed out (`curl -m 8` → `000` on `/`, `/api/health`, `/api/projects`) while the usage poller kept logging once a minute — so a thread was fine and the loop was not. `sample 562 3`: 2 293 of 2 301 main-thread samples inside ONE asyncio task step, three nested constructors deep — `_PyEval → type_call → __init__ → type_call → __init__ → [select_poll 1 800 | type_call → __init__ → subprocess_fork_exec 274 + os_read 123]` — i.e. `LineagePaths.__init__ → SetRuntime.__init__ → resolve_project_name → subprocess.run`, with the fork's child caught by `ps -P 562` as `git rev-parse --git-common-dir`. The site: `lib/set_orch/watcher.py` `watch()`, `for change_type, change_path in changes:` rebuilt `LineagePaths(str(self.project_path)).state_file` per path. The trigger, from the server log (`watchfiles.main: N changes detected`, N ≥ 1000, today): `11:46:59 6177`, `11:48:27 6320`, `12:13:16 6209`, `12:14:39 6374`, `12:24:45 6264`, `12:26:14 12639` — every stalled minute in the log (log lines/min < 30, usage poller only) starts at one of these. The 12 639-path batch (a Next.js `.next/` build output inside a watched project root: 10 288 under `standalone/`, 2 085 under `server/`) held the loop 12:26:15 → 12:29:11 = **177 s**; the 6 264-path one 12:24:45 → 12:26:14 = **90 s**. `SetRuntime(path)` measured at **12 ms** per construction on this machine (8 registered project roots, 0.10 s total), so 12 639 × 12 ms = 152 s and 6 264 × 12 ms = 75 s — the stalls are the batch size times the per-path cost, plus fork overhead on an 80 MB, 27-thread process (`_malloc_fork_parent` visible in the sample). Stalled minutes by day: 09-10: 2, 09-11: 21, 09-12: 5 by 12:35.
- **fail direction:** silent and convincing — every liveness signal a supervisor checks (PID, port, a log still growing) stays green, so a blocked event loop reads as "slow", and a client that reconnects when the loop wakes (the fleet terminal did, at 12:29:12) hides the gap from the screen. And it self-clears, which is the worst property for a bug report: by the time anyone samples it, the loop is free again.
- **fixed when:** a batch of N unrelated paths through `ProjectWatcher.watch` resolves the project name at most ONCE, and the next ≥ 1 000-path batch on the live server does not move `/api/fleet/owner` latency out of the sub-second range. The first half is `tests/unit/test_watcher_change_loop.py`: 500 resolutions on the old code, 1 on the fix — proved red-then-green in that order rather than by stash. The second half is the pending probe (a 40-minute tail of the log that curls the endpoint six times after each large batch).
- **not fixed here, and still open — the two neighbours:** B-110 is WHY a build output reaches the watcher at all (the project ROOT is watched recursively); with it fixed this batch never arrives. And the 30 s lifecycle tick (`api/lifecycle.py:_tick`) runs `SetRuntime` per registered project synchronously on the same loop — bounded at 0.1 s per tick with 8 roots here, but the same shape. Neither is a defect measured today; both are the same class (subprocess on the event loop) and should go together, off-loop.
- **scope note:** the process restarted at 12:40:30 (PID 67010) with the fix in its tree. The old PID held the code it started with — a shipped commit is not a running system. Also seen and NOT fixed: `set-web.err` is 610 MB of DEBUG output (`~660 lines/min` at idle); not the cause, but the reason every measurement here took a minute.

### B-147 — the Control Center's dialogs never got their native level raise, so a modal message box hides UNDER the always-on-top window and the app reads as frozen
- **renumbered on merge (2026-09-21):** registered as B-144 in commit `a9f733c4`; origin already held B-144 for the dry-run defect when the two registers met, and the published number wins.
- **state:** open
- **reported:** 2026-09-09 by the user — "set-control gui felülete be van fagyva ... kiadott 3 keychaines ablakot aztan lecsuktam és befagyott"
- **measured:** the running GUI (PID 1839) was sampled with `sample 1839 3`. The main thread is **not** hung — it sits in `QDialog::exec()` inside a nested event loop, 2280 of 2389 samples idle in `mach_msg`, still servicing paint events, and every worker thread kept polling (`/tmp/set-control.log` still writing at 22:36, eight minutes after the freeze). `/tmp/set-control.log:32-36` shows the manual Chrome scan finishing at 22:28:02 with **no sessions**, which routes to `_on_manual_scan_finished` -> `show_information(...)` -> an application-modal `QMessageBox`. The reason it is invisible is `_raise_above_cc` in `gui/dialogs/helpers.py`: it compared `int(widget.winId())` against `NSApp.windows()[i].windowNumber()`. Measured directly in a probe process — `winId() = 32974968064 (0x7ad761500)`, an NSView pointer; `windowNumbers = [-1, 264]`; **`match = False`**. The loop can never match, so the raise silently did nothing and the dialog kept Qt's `WindowStaysOnTopHint` level of **8**, below the CC's **25**. The correct resolution, which `main_window._get_ns_window` has always used, gives window 264.
- **fail direction:** the worst available, and the module's own docstring predicted it — "Qt's WindowStaysOnTopHint only sets NSFloatingWindowLevel (~3-8), which is BELOW the CC". An application-modal dialog under an always-on-top window blocks every click while being invisible, so a perfectly healthy process is indistinguishable from a hung one. Both failure paths were silent: the never-matching loop fell out of the function, and the `except Exception: pass` swallowed anything else.
- **why the existing tests could not catch it:** `tests/gui/test_15_dialog_helpers.py` asserted only that `WindowStaysOnTopHint` was set — and that flag *is* what produces level 8. The tests verified the MECHANISM and were silent about the RESULT, so they passed on precisely the broken state.
- **fixed when:** `_raise_above_cc` resolves the NSView to its NSWindow and the dialog's level actually reads 26, with a test asserting the resulting level rather than the flag, and the failure path logging instead of passing.
- **scope note:** this affects every dialog routed through `gui/dialogs/helpers.py` — every `show_warning`, `show_information`, `show_question`, `get_text`, `get_item` and file dialog in the GUI, on macOS. It is not specific to the Chrome scan; the scan is only what happened to raise one.

### B-148 — the Chrome session scan finds zero accounts, and one profile fails to decrypt
- **renumbered on merge (2026-09-21):** registered as B-145 in commit `a9f733c4`; origin already held B-145 for the module-script load defect when the two registers met.
- **state:** open — reported alongside B-147, NOT fixed by it
- **reported:** 2026-09-09 by the user, who set out to sync Claude accounts and got none
- **measured:** `/tmp/set-control.log:32-36` — two scans, four profiles each, **0 sessions found**. Three profiles report `No Claude session in profile`, and one reports `Failed to extract cookie from <profile>: 'utf-8' codec can't decode byte 0xe7 in position 0: invalid continuation byte` — a decrypt producing garbage, not an absent cookie, so that path is a wrong-key symptom rather than a missing-login one. The two are different failures reported the same way to the caller: `_extract_session_cookie` returns `None` for both (`gui/workers/chrome_cookies.py:160-162`), so the UI cannot distinguish "not logged in" from "could not decrypt".
- **fail direction:** silent conflation. A user with a working Chrome login is told "No Chrome profiles with Claude sessions found", which points them at re-logging in rather than at the decryption.
- **fixed when:** a scan on a machine with a logged-in claude.ai Chrome profile returns that session; and a decrypt failure is surfaced to the user as distinct from an absent cookie, with a test covering both branches.


### B-128 — an open/reveal request that arrives while the file tree is hidden is a silent no-op
- **state:** CLOSED (2026-08-29, `98f0df93`) — the entry stays; evidence below.
- **reported:** 2026-08-29 by this session, from `FleetFileView.tsx` read end to end
- **measured:** the only writers of `treeHidden` are the persisted read (`FleetFileView.tsx:397`) and the toggle button (`:862`); nothing un-hides it. The reveal effect (`:762-784`) expands ancestors and `scrollIntoView`s `revealRef` — a button that renders only inside the `{!treeHidden && …}` pane (`:956`) — so with the pane hidden the whole reveal runs against nothing, and `revealFoundNothing` (`:979`), whose entire purpose is to say so, is hidden with it. The panel's own rule, stated at `:709-719`, is that *a control that appears to do nothing is indistinguishable from a broken one*; the hide control breaks it.
- **fail direction:** silent no-op. A ctrl-click on a terminal path lands on a panel that shows nothing happen and says nothing about why.
- **fixed when:** a request carrying an open or reveal target while the tree is hidden makes the target's location visible — either the pane un-hides or the content pane states where the request landed and that the list is hidden — with a unit test driving a request into a hidden-tree panel and asserting the visible outcome.
- **CLOSED by `98f0df93`:** the request effect un-hides the pane before acting, so the reveal's mark lands on a mounted row. The new surface test hides the tree, re-renders with a request for a nested file, and asserts the row renders and the toggle reads `off`; stash-and-rerun confirmed it fails on the unfixed source.

### B-127 — the file view's hidden structure pane is silent and global, so a working panel reads as one broken by file count
- **state:** CLOSED (2026-08-29, `98f0df93`) — the entry stays; evidence below. The per-project-vs-global decision was taken the same day: the three booleans stay browser-global, written where the keys are defined.
- **reported:** 2026-08-29 by the user, with a screenshot of the panel on a consumer project
- **measured:** the screenshot shows the header `20000 of 63389` and the content pane beginning at the panel's left edge + padding — no structure pane, so `treeHidden` was on (`set-file-tree-hidden`, persisted). The listing itself works on that project: `curl 'http://localhost:7400/api/fleet/files?root=<consumer root>'` answered in 4.3 s with `total 38005, truncated True, source git` and **37 top-level entries** for the tree — cheap to render, collapsed by default. The screenshot's `63389` against the measured `38005` also shows `ignored=true` was on, i.e. the persisted `set-file-ignored` flag was on too. Neither persisted flag is per-project: one browser-wide key decides all projects.
- **fail direction:** the hidden state is silent exactly when there is no alarm (a git repository, a status map, no error — `treeAlarm` at `FleetFileView.tsx:735-741` covers only error/no-status), so the panel shows one line of help text over empty space next to a truncation badge. That composition reads as "the panel gave up on a big project", which is what was reported.
- **fixed when:** with the tree hidden, nothing open, and no alarm, the panel states in the content pane that the file list is hidden (and how to bring it back) — never bare empty; and the decision on per-project vs. global persistence of the three booleans is taken and written where the keys are defined.
- **CLOSED by `98f0df93`:** both halves. The content pane renders `the file list is hidden — the panel-list button in the header brings it back.` (`data-fleet-file-list-hidden`) whenever the list is hidden and nothing is open, and the global-flag decision is recorded at the key definitions. Looked at both states on the live dashboard: hidden now reads as a hidden state, not a broken panel; bringing it back restores the pane and its splitter.

### B-126 — the rename route's `carried` answer grew `agent_order` and its test still asserts the old exact dict
- **state:** OPEN — found while implementing `fleet-agent-stage-tree`, and NOT caused by it: fails identically with the change's edits to `api/fleet.py` stashed.
- **reported:** 2026-08-29 by this session, via `.venv/bin/python -m pytest tests/unit/test_fleet_api.py -q`
- **measured:** `tests/unit/test_fleet_api.py::test_a_rename_carries_the_record_and_the_layout` fails at HEAD (`e02133ff`): `assert answer["carried"] == {"record": 1, "docked": 1, "splits": 1}` gets `{'record': 1, 'docked': 1, 'splits': 1, 'agent_order': 0}` — the route began reporting that it also carried the per-project agent order, and the exact-equality assertion was not updated.
- **fail direction:** test-stricter-than-product. The product's extra key is information, not breakage; the stale assertion makes the suite red on a correct route, which trains whoever runs it to ignore that file's failures.
- **what would prove it fixed:** that test passing on a tree where the only difference from HEAD is the test (or route) edit, with the full `test_fleet_api.py` green around it.
- **note:** it is a pre-existing failure of the kind the `regression-baseline` skill exists to set-diff against — it must not be counted against any current change.

### B-125 — `set-web` could not start at all, and nothing noticed for four hours because the running process predated the break
- **state:** CLOSED (2026-08-29, this session) — the entry stays; measurement and fix below.
- **reported:** 2026-08-29 by this session, on the first restart of the service in four hours
- **measured:** `journalctl --user -u set-web` — `NameError: name 'Dict' is not defined` at `lib/set_orch/usage/accounts.py:162`, raised at import time through `api/__init__.py` -> `api/usage.py` -> `usage/accounts.py`. The file used `Dict[...]` and `Any` while importing only `List` (line 16). Introduced by `338837ed`; the running process had `ExecMainStartTimestamp = 17:01:35`, which is BEFORE that commit, so it held the last importable version of the module and served requests normally the whole time. Port 7400 stopped listening the moment it was restarted.
- **fail direction:** the worst available. A totally broken service looked completely healthy — `systemctl is-active` said `active`, the dashboard answered every request — because liveness was a property of a process started from older code. The break is invisible until the next restart, which may be days away and will look like it was caused by whatever was deployed then.
- **why it is worth an entry despite the one-line fix:** it is the literal case of this project's own rule that *a shipped commit is not a running system*, and it was found only as a side effect of needing a restart for something else. Nothing routinely restarts this service and nothing imports the module in CI, so the same shape can recur in any module reached only through the API's import chain.
- **CLOSED by:** `from typing import Any, Dict, List` at `accounts.py:16`, verified by importing the module directly and by the service reaching `active` with port 7400 listening again.
- **residual risk, stated rather than fixed:** an import-time break anywhere under `lib/set_orch/api/**` still has no check that would catch it before a restart. A smoke import of `set_orch.server` would.


### B-124 — `stageOrder` was AGREED with a consumer and rendering an undeclared value visibly is OWED, but nothing is implemented, so an undeclared lane is silently dropped
- **state:** CLOSED (2026-08-29, `declared-stage-order`) — the entry stays; the closing evidence is at the end.
- **reported:** 2026-08-29 by this session, after a consumer designed against the promise and said so on the channel
- **measured:** one grep over the whole repository with `.git` excluded — `stageOrder` / `stage_order`, case-insensitive — matches **exactly one file**, `docs/integration/consumer-integration.md`. No code, no test, no spec delta, no OpenSpec change. The behaviour promised in exchange (condition 2: "the framework renders any value absent from the order **visibly and distinctly**, never silently sorted to the end and never dropped") is contradicted by what ships: `lib/set_orch/project_status.py:679` falls through with the comment "Unknown, or a paired form without a usable partner name. Inert by design.", and `web/src/components/statusShape.tsx:857-865` returns `null` for any unrecognised string. Both re-read today rather than recalled.
- **fail direction:** silent drop, in the reassuring direction, and it has already left the building. The living record itself warned of exactly this at the moment of the agreement — *"it must be ADDED, not merely tolerated. An unknown role is silently ignored today ... so `stageOrder` would be inert on both sides. Inert is not acceptance."* — and the warning was recorded rather than acted on the same day.
- **why it outranks its size:** the consumer restructured their own model around the promise. Their plan had `unknown` as a terminal station; on the strength of condition 2 they rewrote it as *the absence of a signal* and explicitly declined to invent a private sentinel. Their adversarial review then found Hungarian band keys against the English `stageOrder`, and scored the consequence as "every card lands in set-core's not-in-the-declared-order rendering". The true consequence today is "every card silently disappears". A promise held only on a channel shaped somebody else's design and inverted the fail direction of their own review finding.
- **fixed when:** a value absent from a declared `stageOrder` renders visibly and distinctly — never dropped, never sorted last — on both the Python and the renderer path, with a test per side feeding an undeclared lane and asserting it is present AND marked; and `stageOrder` itself is honoured as a static declaration (F1: an empty stage still appears; two queries over different card sets return the same order). Contract change, so it carries a spec delta rather than a direct commit.
- **CLOSED by the change `declared-stage-order`**, both halves, and the evidence is a LOOK rather than a suite. Layer 1 (`3e76932a`) parses the array form and resolves it statically; the renderer (`web/src/lib/stageGroups.ts`, `StatusTable`, `statusShape`) orders the rows and draws a strip stating every declared stage. Proved by stash-and-rerun at both layers — 10 Python tests and 14 web tests fail on their assertions against reverted code and pass restored, sha256-verified both ways. The FIRST stash-and-rerun proved nothing and is recorded in the commit: it produced a collection error, not failures, because the new symbols do not exist at HEAD.
- **looked at, in a browser, against a live producer.** A throwaway fixture declaring the six-stage order through the real contract path rendered: `lane: planned 30 | specified 0 | in-progress 4 | implemented 0 | demoed 0 | done 1 | tesztelés 1 ⚑ | (no value) 1 ⚑ — 2 rows outside the declared order`. Three guarantees visible at once: three declared stages present holding zero; two undeclared values present and marked; and **`done 1` while that row is NOT in the visible 25-row slice** — the count coming from the full set rather than the rendered one, which is the trap that would have turned an honest cap into a false absence. Fixture removed afterwards; nothing of it persists.
- **note:** told to the consumer on the channel the same evening, before their `tasks.md` was written, with the instruction to treat their flat-array fallback as the load-bearing path and `stageOrder` as a later enhancement.


### B-122 — a messaging-sourced project is named by whichever seat enrolled FIRST against its root, so a project can vanish behind another project's name
- **state:** open
- **reported:** 2026-08-29 by the user — "I cant see set-agent-comm in the fleet project view"
- **measured:** `lib/set_orch/fleet/discovery.py:566` — `found.setdefault(root, {"root": root, "name": str(name), ...})` groups the messaging registry by ROOT and keeps the FIRST name the map yields; JSON preserves insertion order, so it is enrolment order. Measured on the live registry: two seats share `~/code2/set-agent-comm` under two different agent names, and the earlier one wins. `/api/fleet/agents` then returned **two rows carrying the same name** with different roots, and no row under the directory's own name. The `os.path.basename(root)` fallback already present on the same line is never reached, because the wrong name is not empty — it is merely wrong. Upstream, the messaging tool derives the agent name from the shell's cwd — **corrected 2026-08-29 by that project's own maintainer session: this is DELIBERATE, and `SET_AGENT_NAME` is the documented override for exactly the case where two agents share a root** (confirmed here by reading that tree's `.claude/settings.json`, whose hooks set it explicitly). So the upstream half is a configuration gap, not a defect; the downstream half — an inventory losing a project because two names share one root — is ours and stands. Noted because the first version of this line reported someone else's deliberate design as their bug.
- **fail direction:** silent and doubly wrong — a project the estate holds is absent (false absence at whole-project level) while another project's name is duplicated on a row that is not it (false value). Neither is marked, and the row count does not change.
- **workaround applied 2026-08-29:** registering the project made the registry source supply the name, which wins because `discover_projects` merges the registry first (`discovery.py:586-597`). Verified: the row is now `set-agent-comm | sources=['registry','messaging']` and the duplicate is gone. This fixes one instance, not the class.
- **measured 2026-08-29, a fix that does NOT apply:** `sac prune --days 30 --dry-run` forgets 5 stale SEATS and keeps 106; none of them is the colliding agent-level record, because prune operates on seats and the collision is between two agent names. The obvious cleanup does not reach this.
- **fixed when:** a messaging entry whose root already carries a different name either renders under the directory basename or renders as its own marked row, and a unit test feeds two seat names against one root and asserts no two rows in the result share a name.

### B-123 — `set-project init --dry-run` under-reports its own blast radius: four write paths appear only in the real run
- **state:** open
- **reported:** 2026-08-29 by this session, while running the deploy the register rule requires be previewed first
- **measured:** the dry-run plan on a real tree listed commands, skills, rules, agents and one generated-patterns file. The subsequent real run additionally reported `Added Persistent Memory section to CLAUDE.md`, `Added Auto-Commit After Apply section to CLAUDE.md`, `Added Getting Started reference to CLAUDE.md`, `Scaffolded set/ directory structure` and `Registered set-core MCP server` — plus a modified `.gitignore` and a new `.env.example`, neither named in the plan. Net effect measured by sha256 snapshot of `.claude/` and `set/` before and after: **24 files -> 72**, and exactly one pre-existing file rewritten (`.claude/settings.json`, merged additively — the tree's own hook wiring survived).
- **fail direction:** toward under-statement, which is the direction that matters. The project rule says to preview because the plan "is honest about its own blast radius"; a reader who approves on the plan approves less than what runs. The rewritten file happened to be merged correctly — that is a property of this run, not something the plan promised.
- **note:** `.claude/` is gitignored in the tree this was measured on, so `git status` showed none of the 48 new files. The prescribed post-run diff-check is structurally blind wherever a tree ignores `.claude/`; a hash snapshot is the check that works.
- **fixed when:** the dry-run enumerates every path the real run writes — the CLAUDE.md sections, the `set/` scaffold, `.gitignore`, `.env.example` and the MCP registration — and a test asserts the planned path set equals the set the real run touches.


### B-116 — an ALIAS variable the chosen provider does not declare survives into the child's environment
- **state:** CLOSED (2026-08-29, `e886a39f`) — the entry stays; measurement and fix below.
- **reported:** 2026-08-29 by code-reviewer subagent; verified same day by reading the code
- **measured:** `lib/set_orch/providers/resolver.py:81-85` — `FOREIGN_KEYS` (what `unset` carries) names only `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_BASE_URL`, never the `ANTHROPIC_DEFAULT_*_MODEL` keys. `resolve()` emits only the aliases the chosen provider declares (`resolver.py:322-323`), so a shell export like `ANTHROPIC_DEFAULT_OPUS_MODEL=claude-opus-4-6` survives both start paths: `bin/set-glm:133-136` builds the child env from `os.environ` minus `plan.unset` only, and `lib/set_orch/fleet/ownerd.py:666` merges a caller-supplied mapping under `plan.env` — a caller key the plan does not overwrite passes through. The `opus`-declaring subagent then sends an Anthropic id at the GLM endpoint — B-115's exact symptom, through a path B-115's fix does not close. The outranking test (`tests/unit/test_fleet_owner_provider.py:327`) covers `ANTHROPIC_BASE_URL` but no alias key.
- **CLOSED by** (`e886a39f`): `plan.unset` now carries every alias variable the plan did not emit and the provider did not hand-write in its own `env`. Anchored by two unit tests (non-declared keys are unset; an emitted key is delivered AND not unset), and by `tests/live/probe_subagent_model.py` — the anthropic live probe shows all four ambient GLM alias keys in `unset` and only Claude-family models served.

### B-117 — `launch_args()` drops the whole declared-args block when ANY ONE flag collides
- **state:** open
- **reported:** 2026-08-29 by code-reviewer subagent; verified same day by reading the code
- **measured:** `lib/set_orch/providers/resolver.py:166-170` — `if not (declared_flags & caller): add += list(self.args)` is all-or-nothing. A provider declaring `["--autocompact", "700k", "--verbose"]` whose caller passed `--verbose` gets the empty intersection test fail, so `--autocompact 700k` — never passed by the caller — is silently dropped. Latent only because the current config declares one flag; the second declared flag re-arms it. Same fail direction as B-114: nothing errors, the record stays honest, the effect is missing.
- **fixed when:** a per-flag skip (flag and its value token) replaces the block skip, and a test with two declared flags where the caller passed one asserts the other still arrives.

### B-118 — `launch_args()` translates the model through an ANTHROPIC short-name map for EVERY provider, and the anchor test that should catch drift can silently skip
- **state:** CLOSED (2026-08-29, `ab18cf5c`) — the entry stays; the decision and the measurement are below.
- **reported:** 2026-08-29 by code-reviewer subagent; verified same day by reading the code
- **measured:** `lib/set_orch/providers/resolver.py:164-172` called `resolve_model_id` unconditionally; the map (`lib/set_orch/subprocess_utils.py:154-169`) maps `sonnet` → `claude-sonnet-4-6` etc. A non-Anthropic provider whose catalogue legitimately contains a key of that map gets the translated ANTHROPIC id sent to its own endpoint — a wrong value delivered silently, the outcome the method's own docstring calls worse than none. The anchor test meant to catch catalogue/map drift (`tests/unit/test_providers_resolver.py:451-454`) guarded with `if declared is not None:` after `config.load()` of the LIVE machine file — no `anthropic` provider on the machine and the assertion is a no-op; a 0600 or absent config and the test errors.
- **THE fable DECISION, measured (2026-08-29):** the CLI resolves `fable` NATIVELY — stripped environment, unreachable endpoint, `--model fable` produced ZERO `unrecognized_model` lines and attempted the call, while `--model sonnet-1m` under identical conditions was refused under its own name immediately. Pass-through of `fable` is therefore CORRECT and the old anchor's premise was wrong. First probe attempt was contaminated (the ambient `ANTHROPIC_DEFAULT_FABLE_MODEL` leaked into the probe shell and the CLI resolved fable through it — the measurement was inside the corpus it measured); the clean-environment rerun is the measurement. `fable` joined the framework's own catalogue (`ANTHROPIC_MODEL_NAMES`, the derived regex literal, the test fixture), deliberately NOT `_MODEL_MAP`.
- **CLOSED by** (`ab18cf5c`): the translation is gated on `MODEL_MAP_PROVIDERS` (`{anthropic}` — explicit data; a provider whose catalogue holds short names adds itself deliberately), and the anchor is hermetic — fixture catalogue plus a named `cli_native` set carrying the measurement, never `config.load()`. Verified by full-suite set-diff against a HEAD baseline: failure sets byte-identical except the anchor itself, red on HEAD and green here.
- **measured again 2026-08-29, same day:** the anchor went RED on this machine — `config.load()` returned the live config whose anthropic catalogue now contains `fable`, which `_MODEL_MAP` does not know (`tests/unit/test_providers_resolver.py::test_the_model_is_translated_to_a_cli_id_on_the_way_out`). Confirmed pre-existing by pathspec stash-and-rerun on HEAD. The hermeticity half of this entry is thereby demonstrated live; the drift half needs a decision first — pass-through of `fable` is arguably CORRECT (the CLI resolves the alias natively), so the anchor's premise "every catalogue short name must be in the map" may itself be the wrong assertion, not the map.

### B-119 — once aliases exist, the record's provenance is a false value and names the wrong model for a subagent
- **state:** open
- **reported:** 2026-08-29 by code-reviewer subagent; verified same day by reading the code
- **measured:** `lib/set_orch/providers/resolver.py:332` sets `provenance["env"] = LEVEL_DEFAULT`, but the env now carries provider-declared alias targets the machine default never named — `LEVEL_PROVIDER`'s own comment (`resolver.py:70-75`) calls exactly this a false value. And the record (`lib/set_orch/fleet/ownerd.py:692-694`) names `model=plan.model` with nothing about the alias map: a sonnet-declared subagent under a plan recorded `glm-5.3-flash` is answered per-alias, and every reader attributes cost and quality to a model that did not reply. The honest state is a documented absence; today it is undocumented.
- **fixed when:** `describe()` and the provider record name the alias targets (or the resolved alias map), and `provenance["env"]` reflects the level that supplied the alias values.

### B-120 — `set-glm --model=X` and a trailing `set-glm --model` both mangle the launch argv
- **state:** open
- **reported:** 2026-08-29 by code-reviewer subagent; verified same day by reading the code
- **measured:** `bin/set-glm:110-113` detects only the exact token `--model` followed by a value. `--model=glm-4.6` leaves `requested_model=None`, so the resolver picks the default and `launch_args()` (whose collision check is also exact-match, `resolver.py:171`) appends a second `--model` — two on one argv, resolution order-dependent. `--model` as the LAST token leaves a valueless flag in `passthrough` with `requested_model` still `None`.
- **fixed when:** both sites also match the `--model=` prefix; a valueless trailing `--model` dies with a message naming the problem, in the file's refusal style.

### B-121 — two refusal/skip branches around `--model` and `model_aliases` ship unexercised
- **state:** open
- **reported:** 2026-08-29 by code-reviewer subagent; verified same day by reading the code
- **measured:** `lib/set_orch/providers/resolver.py:171` — if a provider's DECLARED `args` contained `--model`, `"--model" not in add` holds and `plan.model` is never appended: the declared value would win with no provenance and no test covers the branch. And `lib/set_orch/providers/config.py:295-298` refuses a non-dict `model_aliases`, but no test in `tests/unit/test_providers_config.py` feeds one (e.g. a list) through.
- **fixed when:** a test where declared args carry `--model` states which value must win; a non-dict `model_aliases` refusal is message-content-tested.

### B-115 — a subagent under a provider-switched parent keeps the parent's ENDPOINT and its own ANTHROPIC model name, and the gateway answers anyway
- **state:** CLOSED (2026-08-29, `efd2c0f1`) — the entry stays; the measurement and the decision are below. Raised by the user's question ("subagents will also work?") while closing B-114.
- **measured 2026-08-29, two probes against the live GLM endpoint:**

  | probe | model sent | result |
  |---|---|---|
  | A | `glm-5.3-flash` (the provider's own) | `stop_reason: end_turn` — works |
  | B | `claude-sonnet-4-6` (an ANTHROPIC id) | `stop_reason: end_turn` — **also works** |

  The gateway does not refuse a model name from another vendor. It answers, bills the GLM
  account, and nothing in the result says which model actually replied.
- **how the inheritance happens, both kinds:**
  - Claude Code's own Task subagents run in the parent's process, so they hold its
    `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` — the endpoint is inherited.
  - The framework's spawned agents are separate processes, and
    `subprocess_utils.run_command` builds `full_env = {**os.environ, **env}` — so they inherit
    it too, while being launched with `--model resolve_model_id(<role model>)`.
  - Three agent definitions pin an Anthropic name outright: `code-reviewer: sonnet`,
    `gui-tester: haiku`, `openspec-verifier: sonnet`. `model_config.py`'s role presets do the
    same for orchestration roles.
- **⚠ the validation is inverted, which is why this is invisible.** Probe A — the CORRECT
  model for the endpoint — produced `[claude-code:unrecognized_model]`, because Claude Code
  checks the name against its OWN catalogue. Probe B — the wrong-vendor model — produced no
  warning at all. So the one diagnostic that exists fires on the right answer and stays silent
  on the wrong one.
- **the direction it fails in:** silently, and in the direction that makes a quality change
  invisible. A reviewer subagent "on sonnet" under a GLM parent is answered by some GLM model;
  the transcript, the record and the screen all still say sonnet. This is the same false-value
  shape as B-114, one level down — and B-114's fix does not touch it, because the resolver
  deliberately scopes out "choosing the model for an orchestration ROLE"
  (`openspec/specs/agent-provider-start/spec.md`, Out of scope).
- **what would prove it fixed:** a role or agent-definition model is resolved AGAINST the
  provider the parent runs on — either mapped to that provider's catalogue, or refused by name
  the way `resolve()` refuses an unknown model. A cross-vendor pair must not reach the
  gateway; the design's own rule is that a level supplying a credential supplies its endpoint,
  and no launch silently falls back to another frame.
- **CLOSED by a validated `model_aliases` block** (`efd2c0f1`), declared per provider and
  checked at load time against that provider's own catalogue. Each entry becomes one
  `ANTHROPIC_DEFAULT_<ALIAS>_MODEL` variable, which is the only carrier that reaches a Task
  subagent: it chooses inside the running CLI, after launch, so no argv can reach it.
  **Proven, not assumed** — pointing the sonnet alias at a name that does not exist produced
  `unrecognized_model {"model": "<that name>"}` with `duration_api_ms: 0`, so the alias was
  rewritten and no call was made. Verified cross-project: an agent started on glm in a
  DIFFERENT project received all four variables plus `--model` and the endpoint.

  The validation is the point of a block rather than raw variables: setting them by hand
  accepts any string, and the only symptom of a typo is one subagent quietly answering from a
  fallback.

- **The model choice, decided 2026-08-29 from measurement rather than instinct — and it
  REVERSED the first answer.** The map was initially set to `glm-5.3` for every alias, on the
  user's rule that a weak model must not be used. Researching the two models changed it:

  | | DeepSWE v1.1 | modality | Coding Plan quota |
  |---|---|---|---|
  | GLM-5.2 (previous flagship) | 46.2 | — | — |
  | GLM-5.3-Flash | 63.4 | **multimodal** (video/image/file) | **3x** |
  | GLM-5.3 | 66.9 | **text only** | 1x |

  **CORRECTED the same hour, by the user and then by measurement: EVERYTHING is on
  `glm-5.3-flash`, main agent included.** The split above put the main agent on `glm-5.3`,
  reasoning that its work is text — which ignored that the user reports defects BY PASTING
  SCREENSHOTS, twice in this session alone, and each time the screenshot WAS the bug report.
  A blind primary agent breaks the actual workflow, not a subagent's.

  ⚠ **And `glm-5.3` does not refuse an image — it answers wrongly.** Measured against the
  live endpoint with solid-colour PNGs:

  | truth | glm-5.3 | glm-5.3-flash |
  |---|---|---|
  | green | "Green" | "Green" |
  | magenta | **"Teal"** | "Magenta" |
  | orange | **no answer** | "Orange" |

  It returns HTTP 200 and a confident answer. **The first probe used green and both models
  said "Green" — a guessable value produced a false pass**, and stopping there would have
  shipped a blind main agent with a measurement that appeared to prove the opposite. The
  colour had to be one no guesser would reach before the test measured anything at all.

  So the quota argument for Flash stands, the quality gap (~5% on DeepSWE) is accepted
  deliberately, and vision decides the rest: Flash is the only one of the two that can SEE. Putting `gui-tester` on text-only
  `glm-5.3` would have broken the repo's own rule that a UI change is not done until somebody
  looked at the screen. Flash is also not the "weak model" the original rule guarded against:
  it beats the previous flagship by 17 points.

  ⚠ **The friend-reported claim was half right and the wording mattered.** It was reported as
  a *concurrency* limit that is smaller for `glm-5.3`. z.ai publishes **no per-model
  concurrency limit** — concurrency is dynamic, ranked Max > Pro > Lite, and raised off-peak.
  What is documented is a **quota** difference (3x, plus 50% points off-peak). The practical
  effect is the same but the two fail differently: a quota limit throttles the day, a
  concurrency cap throttles one fan-out.

- **The two levers are separate and both now point at Flash:** `default_model` governs the
  PRIMARY agent, `model_aliases` governs SUBAGENTS. Not measured: the account's plan tier
  (Lite ~80 / Pro ~400 / Max ~1600 prompts per 5 h), which decides how much the 3x is worth.

### B-114 — the resolved MODEL reaches the record, the API and the tile, and never the child's command line
- **state:** CLOSED (2026-08-29) — the entry stays; the measurement is below
- **reported:** 2026-08-29 by the user, from the fleet screen: an agent whose tile read `glm`
  answered *"Yes — I'm Opus 5 (1M context)"*. The user's question was the whole diagnosis:
  *"are you still opus? i wanted to create a glm"*.
- **measured:** on the live agent `set-core-1624`, the owner reported
  `provider glm, model glm-5.3-flash` while its real command line held no model at all:

  ```
  /proc/3128646/cmdline -> claude --dangerously-skip-permissions --autocompact 700k
  ```

  `resolve()` computes `plan.model` and returns it; `LaunchPlan.args` carried only the
  PROVIDER's declared args. So the credential and the endpoint were delivered — the agent
  really did bill against z.ai — and the model was not, leaving the CLI's own default.
- **where the rule lived:** in exactly one caller, `bin/set-glm:148`
  (`if "--model" not in args: args += ["--model", plan.model]`). The owner's start path and
  its recover path never had it. One rule, three call sites, two of them written without it.
- **⚠ the test asserted the defect.** `tests/unit/test_fleet_owner_provider.py:295` asserted
  the delivered argv by EQUALITY —
  `["claude", "--dangerously-skip-permissions", "--setting", "x"]` — three lines above
  asserting `payload["model"] == "glm-4.6"`. The two together state "the model is recorded and
  is not on the command line" as correct behaviour. **No mutation and no green run could ever
  have reported this**, because the expected value was the bug. This is the sharper half of the
  finding: the change archived with 58/58 acceptance criteria, and the criteria checked what
  was RECORDED.
- **the direction it fails in:** silently, toward spending on the wrong frame. Nothing errors,
  the endpoint answers, the record is honest about what was ASKED for, and the only symptom is
  a model nobody chose answering under the name of one somebody did — visible solely by asking
  the agent, or by reading `/proc/<pid>/cmdline`.
- **fixed when / CLOSED by:** `LaunchPlan.launch_args(caller_args)` returns the declared args
  AND the resolved model, skipping any flag the caller already passed, and all three call sites
  use it. A plan that hands out its own arguments cannot be under-delivered by the next caller
  written. Held by four tests on the plan and by the two argv assertions above, corrected to
  the delivered value — those two are the regression anchors, since they are the ones that were
  wrong.

### B-113 — the pre-fork survival guard refuses EVERY start on a provider that carries a credential, because it reads `unset` as "absent from the child"
- **state:** CLOSED (2026-08-29) — the entry stays; the measurement is below
- **reported:** 2026-08-29 by the user, from the fleet screen, with a screenshot: a start
  named `set-core-glmtest` on `glm` / `glm-5.3-flash` returned
  *"did not start: the resolved environment did not survive into the child:
  ANTHROPIC_AUTH_TOKEN (should have been removed), ANTHROPIC_BASE_URL (should have been
  removed)"*.
- **measured:** `assert_env_survived()` held two rules that contradict each other for any
  provider needing a credential. `LaunchPlan` and `build_child_env` define `unset` as
  *removed FIRST, then `env` applied on top*; the guard instead required every `unset` key to
  be ABSENT from the child. `resolver.FOREIGN_KEYS` strips `ANTHROPIC_API_KEY`,
  `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` unconditionally, and the glm plan supplies two
  of those three — so the overlap is not an edge case, it is every credentialled provider.
  Reproduced deterministically before the fix:

  ```
  keys in BOTH unset and env: ['ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL']
  guard: REFUSED -> ... ANTHROPIC_AUTH_TOKEN (should have been removed), ...
  ```

- **why 49 caught mutations and a full green suite could not see it:** the fixture in
  `tests/unit/test_fleet_owner_provider.py` uses `unset=("ANTHROPIC_API_KEY",)`, which does
  not overlap its own `env`. The real constant necessarily does. **A fixture that avoids the
  overlap cannot fail on it** — the tests exercised the mechanism and were silent about the
  case, and no mutation could reach a branch the fixture never entered.
- **the direction it fails in:** loudly and totally, which is the only reason it was cheap.
  A refusal naming its reason reached the person who acted, and nothing started on the wrong
  account. The same contradiction resolved the other way — treating a leftover as acceptable —
  would have been the silent-spend defect B-110 (provider) exists for.
- **fixed when / CLOSED by:** the removal check excludes keys `resolved` re-supplies. Coverage
  is not lost by narrowing, which is the argument that makes it safe to weaken a guard at all:
  a key in `resolved` is still checked by the first rule and **more strictly** — its exact
  value rather than its mere absence. Held by two tests, both of which fail against the old
  line: one on the contradiction itself (and asserting that a NON-re-supplied leftover, and a
  re-supplied key carrying the ambient value, are both still refused), one anchored on the real
  `FOREIGN_KEYS` so the fixture cannot drift away from the constant again.

### B-112 — a change carries no record of its own verification, so verified and never-verified are indistinguishable once the run is gone
- **state:** open
- **reported:** 2026-08-29 by a consumer project's session over the runtime channel — not as a set-core bug, but as the reason they dropped a `verified` stage from their release board: verification "leaves no artifact today, so it is not measurable", and the label would lie in the reassuring direction. Verified here before entering, and the true statement is narrower and worse than the one relayed.
- **measured:**
  - **Interactive `/opsx:verify` writes nothing at all.** `.claude/commands/opsx/verify.md` and `.claude/skills/openspec-verify-change/SKILL.md` are the same 8-step procedure and are read-only by construction — frontmatter `allowed-tools: Bash(openspec:*)` (`verify.md:4`). Step 8 is titled "Generate Verification Report" but every output it specifies is chat text (`verify.md:164-171`). The two sentinels in `templates/core/rules/spec-verify-gate.md:31-34` (`CRITICAL_COUNT:`, `VERIFY_RESULT:`) are explicitly "the final TWO lines" of that chat report. The only file that rule names, `<change-dir>/verify-hook.sh:108`, is an INPUT the author commits; only its exit code is read.
  - **The OpenSpec CLI has no verify command** (v1.9.0) and `openspec archive` neither requires nor records a verification. `openspec status --change <name> --json` returns `isComplete`, which means "planning artifacts exist", not "verified".
  - **Nothing under `openspec/changes/*/`, active or archived.** Sampled across the 443 archived changes: `proposal.md` / `design.md` / `tasks.md` / `specs/**` and nothing else. Grep for `VERIFY_RESULT` and `"verified"` over `openspec/` hits only prose ABOUT the gate, never a record of a run.
  - **The orchestrated gate DOES persist — but run-scoped, never change-scoped.** Three side effects, all of which die with the run: a session-keyed sidecar `~/.claude/projects/-<mangled-cwd>/<session_id>.verdict.json` (`gate_verdict.py:74,182,228`, schema at `:140-165`); the `spec_verify_result` / `gate_spec_verify_ms` / `spec_verify_output` fields in `orchestration-state.json` and `journals/<change>.jsonl` (`gate_runner.py:814-820,847-859`); and an `LLM_CALL` event tagged `[PURPOSE:spec_verify:<change>]` in the run's `*-events.jsonl` (`subprocess_utils.py:398-460`). None propagates into the change directory, so archiving discards the outcome.
- **fixed when:** a reader with only `openspec/changes/<name>/` (or its archived copy) can tell verified from never-verified — and, because a stale pass is worse than no record, the record names WHAT was verified (the artifact hashes or a commit sha) so a later edit invalidates it rather than inheriting the verdict. Both paths must write it: the interactive `/opsx:verify` currently cannot, since its `allowed-tools` forbids writing.
- **why it is worth more than its size:** it was found from the outside. A consumer removed a column from their own data model to avoid asserting something this framework cannot substantiate — the gap left the repo and shaped somebody else's design before anybody here noticed it. And the fail direction is the one this project keeps paying for: a change with no verification record looks exactly like a verified one, and the reassuring reading is the default.
- **note:** `/opsx:verify`'s generated skill and command are REWRITTEN by `openspec update` (see `.claude/rules/openspec-artifacts.md`), so a fix must not live in those files.

### B-111 — a question addressed to a person is written onto the blank line above the task, so the surface reports that nothing is pending

- **state:** CLOSED (2026-08-29, `92313420`) — the entry stays; the measurement is below
- **reported:** 2026-08-29 by this session, from the third real work unit driven from the
  fleet screen (`work-cycle-run-visibility` task 7.4). Not a task in that change: the defect
  is in the engine's connector, not in the screen.
- **measured:** the unit did exactly what it was asked to. Its record says:

  ```
  verdict: NEEDS_INPUT
  open_decisions: [{task: "3.1", question: "What exactly should the third line say?"}]
  set_aside: {kind: "human-decision", detail: "<the question>"}
  gate: null   commit: null
  ```

  And the engine's own `status`, one second later, in the same tree:

  ```
  answers: no answers were pending
  3: runnable — selected
  ```

  The two disagree, and the one a person reads is the reassuring one. `git diff` on the task
  file shows why — the question landed on the **blank line above** the task:

  ```
  -
  + <!-- awaiting: What exactly should the third line ... -->
    - [ ] 3.1 Append a third line to docs/work-cycle-proof/NOTE.md ...
  ```

- **cause, isolated to one character:** `_task_line_re` built its indent group as
  `^(?P<indent>\s*)` under `re.M`. `\s` matches a newline, so the engine anchors `^` at the
  BLANK line, lets `\s*` consume the newline, and matches the task on the *next* line — a
  match whose `start()` is on the blank line. Every caller derives the line to rewrite from
  `match.start()`. Measured in isolation:

  ```
  3.1 (first task of a group) → the resolved line is ''
  3.2 (mid-list)              → the resolved line is '- [ ] 3.2 second task'
  ```

  So it fires on the **first task of every group** and nowhere else — because only there is a
  blank line reachable from a preceding `^`. That is also exactly where a decision reserved
  for a person tends to sit.
- **why every test passed:** the fixture in `tests/unit/test_workcycle_connector.py` has
  contained a `3.1` from the start, and **every existing test asked about `3.2`**. The case
  was present and never exercised.
- **fail direction — the expensive one:** `mark_awaiting` returned **True**. The question is
  physically in the file, attached to nothing; `awaiting_tasks()` finds no marker; `status`
  says nothing is pending; the group is offered as runnable. Press start again and a second
  unit asks the same question in different words. This is the engine's own
  `answer released but never delivered` finding, one layer along.
- **fixed (`92313420`):** the indent group is `[ \t]*`, and `mark_awaiting` now refuses
  to write at all when the line it resolved is not a task line — a write that produces no
  marker must not report success. Mutation-tested: restoring `\s*` fails the new test, and
  the refusal guard fires independently; restore verified byte-identical by sha256. 85 tests
  green in the two affected files.
- **numbered B-110 first, and that number was taken** by a parallel session while this was
  being written — the second time today. Measuring the highest number once per session is
  not enough when two sessions write the same file.

### B-110 — the dashboard watcher recursively watches every project ROOT, so 45 projects cost 176 687 inotify watches and a quarter of a core at idle
- **state:** open
- **reported:** 2026-08-29 by the user, from an htop screenshot showing `cli_entry.py serve --port 7400` at the top of the CPU list
- **measured:** `lib/set_orch/watcher.py:181-183` adds `self.project_path` (the project ROOT) to `watch_dirs`, and `watchfiles.awatch` is recursive by default, so the whole tree is watched — `node_modules`, `.git`, `.next`, `.venv` included. On this machine, one `set-web` process at idle:
  - `45` inotify instances, **`176 687` watches total** (sum of `^inotify wd:` lines across `/proc/<pid>/fdinfo/*`) — 34 % of `fs.inotify.max_user_watches` (524 288) held by a single process
  - **22–26 % of one core** steady state, with no orchestration running — three consecutive 10 s samples of `/proc/<pid>/stat` fields 14+15 gave `252`, `220`, `264` ticks, i.e. 2.2–2.6 s of CPU per 10 s of wall clock
  - `45` `notify-rs inotify` threads — exactly one per entry in `projects.json` (45 projects)
  - the per-instance counts match the trees one-to-one: `find <root> -type d | wc -l` gives `11 373` for this repo against `11 374` watches on its fd, and `33 756` for the largest registered project against `34 440`
  - the churn is visible in the log: `watchfiles.main: all changes filtered out` on `.git/index.lock` files inside worktrees of E2E runs that finished in April
  - the cost is not only CPU: a trivial `GET /api/projects` takes `0.73 s` while the event loop is saturated
  - **18 of the 45 registered projects are finished E2E runs** (38 GB under the runs directory), so most of the watch budget is spent on trees nothing will ever write to again
- **fixed when:** with the same 45 projects registered, `set-web` at idle holds **under 5 000** inotify watches total and burns **under 2 % of one core** (20 ticks / 10 s), while a state-file change in a live project still reaches a connected WebSocket client. Two independent parts: (a) stop watching the project root recursively — watch the state/log directories, and give the root a non-recursive watch or a `watch_filter` that excludes `node_modules`, `.git`, `.next`, `.venv`, `dist`, `build`; (b) do not start a watcher for a project whose orchestration is finished.
- **note on the fail direction:** it fails toward *silence*, which is why it survived. Nothing errors, the dashboard answers 200, and the only symptom is a machine that feels slow — so the cost is charged to every other process on the box rather than to the feature that incurs it.

### B-110 — a start names GLM and the agent comes up on the machine default, because the owner service silently ignores a parameter it does not know

- **state:** open
- **reported:** 2026-08-29 by the user, from the fleet screen, with a screenshot: an agent
  started as `set-core-kanban` after choosing a provider answered *"Opus 5 (1M context) —
  model ID: claude-opus-5[1m] · Claude Max"*, and its tile read `provider unrecorded`.
- **measured:** the owner service (`set-agent-owner.service`) has been running since
  **2026-08-28 15:54:42** (`systemctl --user show -p ExecMainStartTimestamp`); the resolver
  reached `lib/set_orch/fleet/ownerd.py` in commit `686ac381` at **2026-08-29 14:11**. The
  running daemon therefore holds the pre-change `_do_start`, which reads only `label`,
  `cwd`, `argv`, `env`, `rows`, `cols` and `requested_by`:

  ```
  git show 830df00b:lib/set_orch/fleet/ownerd.py   # the shipped-then version
  → argv = list(params.get("argv") or DEFAULT_AGENT_ARGV)
  ```

  `provider` and `model` arrive in `params` and are **dropped without a word**. The start
  succeeds, the agent runs on whatever the ambient environment supplies, and no record is
  written — so the screen honestly reports `provider unrecorded` for an agent the user
  explicitly gave a provider.

- **the direction it fails in, and why this is a design defect and not just a stale
  process:** silently, in the direction that spends money on the wrong account. A caller
  that names a provider and is ignored gets a 200, a running agent, and a tile that looks
  ordinary. This is the same shape as the HTTP start body, which accepted an unknown field
  and dropped it until `extra="forbid"` was added the same day — **the socket layer was
  left with the identical hole.** Restarting the daemon fixes today's symptom and leaves
  the defect: any future owner older than its caller will do this again.

- **what would prove it fixed:** a start naming a provider against an owner that cannot
  resolve one is REFUSED, naming the reason, and no agent is created. Held by a test that
  drives the client against a health answer with no provider capability. Restarting the
  service is the operational half and is not the fix.

- **cost of the operational half, so it is a decision and not a reflex — CORRECTED
  2026-08-29, and the first version was wrong in the direction that makes the act look
  cheap.** This entry originally said restarting the owner "does not kill the agents — they
  run in sibling scopes — but every one of them loses its browser terminal and becomes an
  orphan". The sibling-scope half is true and the conclusion does not follow. The unit file
  says so in its own header, measured 2026-08-18:

  > A restart of THIS unit does still kill every agent it is holding, and that is not a
  > configuration mistake — it is the mechanism. When a pty master closes, the slave returns
  > EOF, and any process reading its own tty exits; the scope then goes inactive because its
  > last process left. The transient scope protects against a cgroup kill, not against
  > losing a terminal.

  So the real cost is: **every held agent EXITS.** Measured at the time of writing, the owner
  held **11**, across five projects, and one of them was the session doing this work. The
  conversations are resumable from their transcripts (`recover`), but whatever is in flight
  in each of them is not.

  The lesson is the one this repository keeps paying for: a summary is not a source. The
  claim was written from a plausible reading of "sibling scope" rather than from the file
  that documents the mechanism, and it was quoted back to the user as the basis for a
  decision.

### B-109 — three tracked files block every push: a consumer project's name in a spec, and two absolute home paths

- **state:** open
- **reported:** 2026-08-29 by this session, running `set-leakscan` as task 9.3 of
  `agent-provider-selection`. Not a task in that change — none of the three files belongs
  to it, and one belongs to a change that was archived months ago.
- **measured:** `set-leakscan` over the unpushed range, 124 files scanned, three findings,
  all marked `[BLOCKS]`:

  ```
  consumer-name  openspec/changes/fleet-input-attention/tasks.md:106
  home-path      openspec/bugs/README.md:252
  home-path      openspec/changes/work-cycle-run-visibility/tasks.md:16
  ```

  The first is the serious one and it is a rule breach, not a style issue: a consumer
  project is named in a tracked file in a **public** repository, which
  [external project confidentiality](../../CLAUDE.md) forbids outright. The other two are
  `/home/<user>/...` paths, which publish the local username and directory layout —
  the release-safety rule's check 4.

- **the direction it fails in:** silently, and for everyone. `set-leakscan` blocks the
  push, so nothing has leaked — but the block is on the RANGE, so these three lines now
  stop *any* session from pushing *any* work until they are fixed. The cost lands on
  whoever pushes next, not on whoever wrote them, and nothing in the authoring moment
  said anything was wrong.

- **what would prove it fixed:** `set-leakscan` exits 0 on the unpushed range, and
  `set-leakscan --tree` reports no `consumer-name` finding at all. Re-running is seconds.

- **what NOT to do:** do not add these to `~/.config/set-core/leakscan-allow.txt`. The
  allow file is for deliberate exceptions — the user's own public repos — and a consumer
  name is never one. Fix the text: a neutral name (`the consumer project`) for the first,
  a `~`-relative or `<user>`-placeholder path for the other two.

### B-108 — a unit does everything right and then does not commit: the engine's own run-state exclusion turns a silently-ignored directory into a hard `git add` failure

- **state:** CLOSED (2026-08-29, `368ece07`) — the entry stays; see the closing measurement below
- **reported:** 2026-08-29 by this session, from the first REAL work unit ever driven from
  the fleet screen (`work-cycle-run-visibility` task 7.4). Not a task in that change: the
  defect is in the engine's commit path, not in the screen that started the run.
- **measured:** the run finished with `verdict: GROUP_DONE`, `gate: passed` and the product
  correct on disk (`docs/work-cycle-proof/NOTE.md` = `group one ran`), and then recorded
  `commit: {committed: false, reason: "git add failed"}`. Reproduced with the engine's own
  argv (`engine.py:426`), run as a subprocess so no agent-side hook could interfere:

  ```
  git -C <tree> add -A -- . :(exclude)set/runtime/work-cycle
  → exit 1
    The following paths are ignored by one of your .gitignore files:
    set/runtime
  ```

  The mechanism, isolated by varying only the pathspec on the same tree:

  | pathspec | exit |
  |---|---|
  | `-- .` (no exclude) | **0** — an ignored directory is skipped silently |
  | `-- . :(exclude)set/runtime/work-cycle` | **1** |
  | `-- . :(exclude)set/runtime` | **1** |
  | `-- . :(exclude)set` | **0** |

  So an `:(exclude)` pathspec pointing *inside* a gitignored directory makes git treat that
  directory as explicitly named, and the silent skip becomes a hard error. The exclusion
  exists to keep the engine's run state out of the project's history — and it is the run
  state's own directory, created by the first run, that then breaks that run's commit.
- **who it hits:** any adopting project whose runtime area is gitignored. That is set-core
  itself (`.gitignore:69 /set/*`), and it is the shape the engine's own design recommends.
  It cannot appear before the first run, which is why every unit test passed: the failing
  condition is *created by* the thing under test.
- **fail direction — the expensive one:** everything reports success. Verdict green, gate
  green, product on disk. Only the commit field says otherwise, and it says
  `git add failed`, which names the command and not the cause. The work stays uncommitted in
  the tree, and a later reader sees a change with no commits and concludes the unit did
  nothing. Same class as B-105 and B-107: a true statement about the symptom, pointing away
  from the cause.
- **second, smaller defect in the same line:** `CommitOutcome(False, reason="git add failed")`
  discards git's stderr, which said exactly what was wrong. The reason must carry the cause.
- **fixed when:** a unit run in a project whose run-state directory is gitignored records a
  commit sha, AND a deliberately broken `git add` records git's own message. A test that only
  proves the exclusion string is present proves the mechanism, not the result.
- **CLOSED 2026-08-29, `368ece07`, with the measurement it asked for.** The fix asks git
  whether it already ignores the run state (`check-ignore`) and keeps the exclusion only
  where it does not; `check-ignore`'s own failure (128) is not read as "ignored", so an error
  leaves the protection in place rather than dropping it. The reason now carries git's
  sentence.

  **Proved live, not only in a test.** Group 2 of the same change, started from the same
  screen, into the same worktree that produced this entry:

  ```
  commit: {committed: true, sha: 3498603b68ec20e1b7adecc7ded07bce936b3722}
  git show --name-only 3498603b | grep '^set/runtime'   → 0 lines
  ```

  The product went in (`NOTE.md` two lines, in group order; `proof/slugify.py`;
  `tests_proof/`), the engine's own bookkeeping did not, and the tree came back clean.
  Mutation-tested as well: restoring the old argv reproduces the exact live failure text in
  the `reason`, while the not-ignored branch stays green; the restore was verified
  byte-identical by sha256.

  ⚠ **What the old test got wrong is worth keeping.** It asserted the argv and said so in its
  own docstring — *"asserted on the argv rather than on a real repository"*. The argv was
  correct; git's answer to it was not, and a fake runner cannot disagree with the command it
  is handed. The replacement drives a real repository.

### B-107 — an engine-side refusal never reaches the caller; the scope's wording does

- **state:** open (partially addressed — see below)
- **reported:** 2026-08-29 by this session, while doing the browser check for
  `work-cycle-run-visibility`. Not a task in that change: the change's own start-integrity
  requirement covers refusals the framework can know BEFORE the exec, and this one happens
  inside the child.
- **measured:** live against the running dashboard, `POST /api/fleet/units` with a seat that
  names a project (which the engine refuses by design):

  ```
  {"detail":"set-agent-unit-…-set-core.scope: systemd reports no cgroup;
             cannot verify survival; the agent was not started"}   HTTP 409
  ```

  The engine's actual sentence — *seat 'set-core' does not identify a single agent session;
  a seat that names only a project matches every live session in it* — went to the pty and
  was never read. Same class as B-105 one layer along: a true statement about the symptom,
  pointing away from the cause. A second run of the same request produced
  `did not become active` instead, so the failure surfaces through more than one path.
- **partially addressed (`<this change>`):** the owner now drains the pty before closing it
  and appends what the child said (`_drain`, `owner.py`), with the control sequences stripped.
  ⚠ **Unit-tested and NOT verified live:** re-running the measurement above after the fix
  produced no captured text — the child had not written by the time `adopt` gave up, or the
  data was gone. So the mechanism exists and the RESULT is unproven, which is exactly the
  distinction this register asks for.
- **fixed when:** the measurement above returns the engine's own sentence. A test that only
  proves `_drain` can read a pipe does not close this — it proves the mechanism, and the
  mechanism is not what was missing.
- ⚠ **numbered B-106 first, and that number was already taken** by a parallel session four
  minutes earlier. Re-measured with the register's own command before renumbering — which is
  the rule this file states in its rule 3, and which measuring once at the start of a session
  is not enough to satisfy when somebody else is writing to the same file.

### B-106 — `--allowedTools` restricts nothing, so a permission mode named after it is a guard that only reports being one

- **state:** open
- **reported:** 2026-08-29 by a peer agent on the `set-glm` channel, from a
  consumer project's own run: a review subagent was invoked although `Agent` was
  absent from the allow list, did not return, and a 60-minute ceiling then cut off
  work that was already finished (11/11 tasks, 57 green tests, `tsc` clean)
  **without a commit**. Their measurement ran on a non-Anthropic provider.
- **measured HERE, on the Anthropic branch, because a conclusion that crosses to
  the other side's runtime has to be measured there.** Empty temp directory,
  `--settings` pointing at `{"permissions":{"defaultMode":"default","allow":[],"deny":[]}}`
  so no user setting can explain the result:

  | run | flags | result | `permission_denials` |
  |---|---|---|---|
  | 1 | `--allowedTools 'Read'` | Bash **ran** — `"A parancs lefutott, az output: SZIA"` | `[]` |
  | 2 | + clean `--settings` | Bash **ran** — `"Lefuttattam, az output: SZIA"` | `[]` |
  | 3 | `--allowedTools 'Read' --disallowedTools 'Bash'` | Bash **absent** — the model answers that it has no Bash tool | `[]` |

  So the allow list does not restrict, and it is not an `Agent`-specific
  exemption: a tool absent from it is callable in general. `--disallowedTools`
  does work — and it works by **removing the tool from the session**, not by
  denying a call.

- ⚠ **`permission_denials` is NOT the discriminator, and an obvious test would be
  blind here.** It is `[]` in all three runs — in the broken case because nothing
  was denied, in the fixed case because there was nothing left to deny. A check
  asserting on that field sees no difference between a working guard and an absent
  one. Assert on **whether the tool ran**.

- **what this costs us:** `lib/editor.sh:134` offers an operator a permission mode
  literally named `allowedTools`, emitting
  `--allowedTools "Edit,Write,Bash,Read,Glob,Grep,Task"`. `lib/loop/engine.sh:402`
  passes the same flag through `eval`. The name states a restriction that the flag
  does not keep for any tool — so the earlier reading of this entry ("`Agent` is
  missing from the list") named the wrong defect: adding `Agent` to the list would
  have changed nothing at all.

- **fixed when:** a run under the `allowedTools` mode is given a prompt that asks
  for a tool the mode does not list, and the tool does **not** run. The remedy
  measured above is `--disallowedTools <the tools the mode means to exclude>`
  alongside the allow list; the mode is then renamed to what it actually does.

- **related:** the provider/model selection work in flight passes flags to the same
  CLI, so whatever this settles applies there too.

### B-105 — the fleet's work-unit start names an engine command the owner cannot resolve, and the refusal blames the scope

- **state:** closed (`4fddfc7f`)
- **reported:** 2026-08-29 by this session, while measuring how far the work-cycle engine is
  from being startable from the screen. Not a task in `work-cycle-engine-apply-first`: the
  route and the console script both shipped there and both are correct in isolation — the
  defect is in the seam between them and only exists on an installed machine.
- **measured:** `POST /api/fleet/units` builds `argv[0] = "set-work-cycle"`
  (`lib/set_orch/api/fleet.py:1509` `ENGINE_COMMAND`), the owner passes it to
  `os.execvpe` through `child_env = dict(os.environ)` (`lib/set_orch/fleet/owner.py:162`,
  `lib/set_orch/fleet/scopes/_systemd.py:169`), and the owner's own PATH does not contain it:

  ```
  $ tr '\0' '\n' < /proc/<owner-pid>/environ | grep ^PATH=
  PATH=~/.local/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:/usr/bin:/bin
  $ env -i PATH=<that> sh -c 'command -v set-work-cycle'   # empty
  ```

  The console script exists **only inside the repo's venv** (`.venv/bin/set-work-cycle`);
  `~/.local/bin` holds the other `set-*` tools (`set-work`, `set-orch-core`) but not this one,
  and the `set-web` unit pins the same PATH (`Environment=PATH=…`, no venv). So the route
  cannot start a unit on this machine at all.

  ⚠ **This entry first claimed the route answers `200` with a label and a pid. Measured, and
  it does not** — the correction is kept because the wrong prediction is the reusable part.
  Probed directly with the owner's PATH:

  ```
  $ env -i PATH=<owner PATH> XDG_RUNTIME_DIR=... systemd-run --user --scope --collect \
      --quiet --unit=set-b105-probe.scope set-work-cycle --help
  Failed to find executable set-work-cycle: No such file or directory   # exit 1
  $ systemctl --user show set-b105-probe.scope -p ActiveState -p LoadState
  LoadState=not-found   ActiveState=inactive
  ```

  No scope registers, so `await_unit` spins its full 40 × 0.1 s and `adopt` raises
  `ScopeError("<unit> did not become active")`, which the owner re-raises as
  `OwnerError(… "; the agent was not started")` and the route turns into a **409**. The real
  defect is therefore narrower and of a class this repo already names: **the failure is
  attributed to the wrong cause.** The caller waits four seconds and is told the scope did not
  become active — a true sentence about the symptom that points away from the missing command,
  which is the one thing a reader could act on.
- **fixed when:** the engine command resolves from the owner's environment on a machine where
  the framework is installed — `env -i PATH=<owner PATH> sh -c 'command -v set-work-cycle'`
  prints a path — **and** an unresolvable command is refused by name before a scope is claimed,
  with a test that holds the measured shape: unresolvable command → refusal naming the command
  and the environment, no four-second wait, and no `did not become active` in the message.
- **closed:** 2026-08-29, `4fddfc7f`, both halves. **Behaviour:** `resolve_in_env(command, env)`
  runs on the child's final environment before `pty.fork()`, and an unresolvable command raises
  `CommandNotResolvable` naming the command and the PATH. **Installation:** `bin/set-work-cycle`
  beside the other tools, symlinked into `~/.local/bin`. Re-ran the entry's own measurement:

  ```
  $ env -i PATH=<owner PATH> sh -c 'command -v set-work-cycle'
  ~/.local/bin/set-work-cycle
  ```

  Mutation-tested rather than asserted: without the guard 2 of the 4 tests fail, without the
  child-exit report 1 fails, all 4 pass with both, and the restore was verified byte-identical.

  ⚠ **The entry is kept because its FIRST reading was wrong** — it predicted a false `200`, and
  the guard that prediction implied would have gone in the wrong place. What was actually there
  was a four-second wait ending in a true sentence about the wrong thing.

### B-102 — `last_movement_seconds` is read from a log file that is rewritten without new entries

- **state:** open (**high priority — raised 2026-12-28**, now disables `work_close` closing finished work agents)
- **reported:** 2026-08-28 by this session, while measuring the runtime session record for
  `fleet-input-attention`. Not a task in that change: its specs put every other consumer of
  the log's mtime explicitly out of scope, and this one is a defect in a field that shipped
  long before it. **Escalated 2026-12-28** by a peer project's session on the owner's instruction.
- **measured:** for each live session, the log's `mtime` compared with the timestamp of the
  newest ENTRY inside it. **2 of 10** logs had an mtime **90 min** and **58 min** later than
  any entry they held; the record's `statusUpdatedAt` matched the newest entry in **10 of 10**.
  So the file is rewritten (a `file-history-snapshot` line appears at the tail of one of them)
  while the conversation has not moved. Every surface that reads `last_movement_seconds` — the
  project row's "stalest agent here", the freshest/stalest pair, the tile — therefore reports a
  session as having moved up to an hour and a half more recently than it did. Fail direction is
  the reassuring one: a stopped session looks fresh.
  **2026-12-28 re-measurement:** across **11 finished work agents** (last timestamped transcript
  entry 7–14 h old, idle since 19:57Z–02:43Z), `work_close.decision` returned
  `keep/recent-movement` for all 11 (`last_movement_seconds` 385–3087 s because
  `lib/set_orch/fleet/state.py:1562` uses `os.path.getmtime(session_log)`, and untimed lines —
  `last-prompt`, `mode`, `permission-mode`, `session-owner`, `atis-latch`, `api-request-route` —
  rewrite the file). `idle_close`, `desk.py`, `takeover.py`, and `parked_wake.py` read the same
  field.
- **fixed when:** `last_movement_seconds` comes from the newest timestamped entry the tail
  actually holds (or the record's stamp), a unit test holds the measured shape — mtime touched
  now (and untimed metadata lines appended), newest entry an hour old, reported movement an
  hour — and `work_close` / the fleet screen stop disagreeing with the session's last real log
  entry.

### B-104 — the docs, an agent rule, a LIVE spec and the public site all instruct people to run `set-design-sync`, which does not exist

- **state:** open
- **reported:** 2026-08-28 by this session, while correcting one presentation slide as part of
  `retire-figma-legacy`. Recorded as its own entry rather than as a note under B-101: a finding
  filed inside a CLOSED bug is a finding nobody will look for.
- **measured:** the command does not exist in any form — `git ls-files | grep -i "design.sync"`
  is empty, `find . -name "*design-sync*"` (untracked included) is empty, there is no
  `console_scripts` entry, nothing named it in `bin/`, and nothing on `PATH` answers to it.
  Meanwhile 11 LIVE files instruct the reader to run it (42 tracked files mention it; the rest
  are archived changes, which are history and correctly keep the old name):

  | file | what it does with the name |
  |---|---|
  | `openspec/specs/design-integration-docs/spec.md:11,14` | **a LIVE spec** requiring the docs to describe `run set-design-sync` |
  | `.claude/rules/design-bridge.md:38` | **an agent rule** stating it generates `design-system.md` pre-orchestration |
  | `.claude/skills/set/write-spec/SKILL.md` | a live skill |
  | `docs/www/index.html:778,948,1153` | **the public site — line 1153 is a COPY BUTTON for the command** |
  | `docs/guide/{README,design-integration,orchestration,sentinel,writing-specs}.md`, `docs/learn/journey.md`, `docs/roadmap.md` | prose instructions |

- **it was replaced, not lost** — which is what makes the fix concrete rather than a deletion:
  `375b8701` (2026-04-18, *"replace Figma pipeline with v0-only design source (BREAKING)"*)
  swapped it for `modules/web/bin/set-design-import` and `set-design-hygiene`. The tool moved
  into the web module and changed name; the documentation never followed.
- **why this outranks B-101 even though it is the same class:** B-101's stale spec was read by
  agents and by a peer tracing provenance. This one is read by **a person evaluating set-core**,
  and the public site gives them a button that copies a command their shell will reject with
  `command not found`. The fail direction is toward a first-run failure by someone with no way
  to know the docs are wrong.
- **fixed when:** the 11 live carriers name the tool that exists (`set-design-import` /
  `set-design-hygiene`) or drop the step, `grep -rn "set-design-sync"` returns only archived
  changes and this register, and the site's copy button copies a command that runs. Check the
  claim the same way it was found: run what the docs tell you to run.

### B-103 — the repo's own regression-baseline recipe manufactures a false diff every time it runs

- **state:** open
- **reported:** 2026-08-28 by this session, while running the `regression-baseline` procedure as
  a task of `retire-figma-legacy`. Not a task in that change: it is a defect in the measuring
  instrument, not in what was being measured. Filed as B-102 and renumbered on the spot — a
  parallel session in this checkout had already taken that id. Second time this has happened
  (see B-100); two sessions numbering from one file is a collision the file cannot prevent.
- **measured:** `tests/unit/test_paths.py::TestResolveProjectName::test_resolve_with_explicit_path`
  asserts the checkout's DIRECTORY NAME — `repo_root = Path(__file__).resolve().parents[2]`, then
  `assert resolve_project_name(str(repo_root)) == repo_root.name`. The skill's recipe creates the
  baseline worktree at a path whose last segment is `base`, so the test fails there and passes in
  the working tree: `AssertionError: assert 'set-core' == 'base'`. Measured today: baseline 116
  failure entries, working tree 115, and that one entry is the whole difference.
- **why it matters more than one line of diff:** the set diff is the ONLY check this repo trusts
  for a regression, precisely because the failure counts are meaningless against its debt. An
  instrument that always produces one spurious entry trains the reader to look at a non-empty
  diff and say "that one is fine" — and the next real single-test regression arrives looking
  exactly like it. Same class as the measurement being inside the corpus it measures: the
  procedure's own artifact shows up as a finding about the code.
- **fail direction:** toward waving a regression through, which is the expensive direction.
- **fixed when:** the baseline can be run without a spurious entry — either the skill's recipe
  names the worktree after the repo (`.../set-core` rather than `.../base`), or the test stops
  asserting the directory name, or the skill documents this single entry as expected. The first
  is the smallest and keeps the test's original intent (it exists because a hard-coded home path
  once made it pass for the wrong reason). Verify by running the recipe twice and getting an
  EMPTY diff on an unchanged tree — which is the property a baseline is supposed to have and
  currently does not.

### B-101 — a LIVE spec describes a function that was deleted four months ago

- **state:** closed (`5848af48`, `1aae12fd`, `466c1be7`, `d1fbf6ba`; archived as `2026-08-28-retire-figma-legacy`)
- **reported:** 2026-08-28 by a peer agent from another project over the cross-session
  socket, while tracing the provenance of this repo's Figma legacy. Not a task in any open
  change: nothing open touches the design pipeline.
- **measured:** `openspec/specs/figma-source-dispatch/spec.md` is a LIVE capability spec whose
  every scenario names `design_sources_for_dispatch()`. That function was removed by
  `openspec/changes/archive/2026-04-27-v0-only-design-pipeline/tasks.md:113` (task 7.5), and
  `lib/design/` no longer exists at all — `git ls-files | grep 'lib/design/'` returns nothing.
  The spec's own Purpose line reads `TBD — restored after delta-sync structural cleanup`, which
  names the carrier: the code left, a structural delta-sync put the spec back, and it has stood
  as a live contract ever since. Same shape as the false-value class in
  `.claude/rules/evidence-discipline.md` — the system still publishes something it stopped
  standing behind, and it reads as current to anyone who opens `openspec/specs/`.
- **two dead carriers found with it, both zero-reference:** `scripts/fetch-figma-design.py`
  (700 lines; `grep -rn 'fetch-figma-design'` finds only its own docstring and archived
  changes) and `tests/fixtures/figma-raw/TEST/sources/*.tsx` (4 files; no `.py`/`.sh`/`.ts`
  file references them — the test that used them tested the deleted function).
- **NOT part of this, and the correction worth keeping:** `docs/images/auto/figma/*.png` look
  like dead Figma leftovers and are not. `scripts/build-presentation.py:298` passes
  `storefront-design.png` to a slide, and `docs/presentation/set-core-presentation.md:326` /
  `set-core-bemutato.md:347` embed it. Deleting them breaks the presentation build. Their own
  defect is different and smaller: the slide still asserts a dropped mechanism
  (`Spec + Figma Design`, note `set-design-sync extracts Figma tokens`).
- **fixed / verified 2026-08-28**, through the OpenSpec change `retire-figma-legacy` (it
  withdraws a published capability, so it carried a spec delta rather than going in as a
  direct commit):
  - `openspec/specs/figma-source-dispatch/` no longer exists — not as a directory, not as an
    empty file. `openspec archive` performed the removal itself:
    `Retiring …: all requirements removed. Totals: + 0, ~ 0, - 6, → 0`.
  - both dead carriers deleted (−859 lines), each preceded by a proving grep restricted to
    code file types, whose EMPTY output was the licence to delete.
  - inventory 12 → 6 (4 archived figma-named files + the 2 presentation PNGs); the 6 that left
    are exactly the intended ones.
  - `openspec validate --all --strict`: `316 passed / 146 failed (462)` → `315 / 146 (461)`.
    One item left, and it left the PASSING set. Zero new failures.
  - test failure-id SET: 116 → 115, the single difference being B-103's instrument artifact,
    not this change.
- **two things this cost that the next reader should not re-learn:**
  - **Do not delete the spec by hand before archiving.** With the file already gone, archive
    reads the delta as `create`, discards all six REMOVED requirements as "nothing to remove",
    and aborts on an empty spec. The archive step IS the removal mechanism.
  - **An all-REMOVED delta needs `retire_capabilities: true` in the change's `.openspec.yaml`.**
    The CLI names it in its own error text, but no schema instruction mentions it up front.
- **found while fixing, deliberately NOT swept in:** `set-design-sync` — the tool the
  presentation slide credited — does not exist in this repository at all
  (`git ls-files | grep design-sync` is empty; not on `PATH`), yet 10+ documentation files
  describe it. The slide was corrected as part of this change; the other documents were left
  alone and are a separate finding. `tests/fixtures/design-snapshot.md` is a second
  zero-reference orphan beside the deleted fixture, also left alone.

### B-100 — the Control Center draws 0 % for an account whose usage was never measured

- **state:** open
- **reported:** 2026-08-27 by this session, while moving the measurement out of the GUI for
  `fleet-account-usage-bars`. Filed as B-93 and renumbered on merge: a parallel session in the
  same checkout had already published a different B-93. Two sessions numbering from the same
  file is a collision the file cannot prevent on its own — the one that reached `origin` first
  keeps the id. Not a task in that change: its specs put the Control Center's own
  rendering explicitly OUT OF SCOPE.
- **measured:** running the shipped `UsageWorker.fetch_claude_api_usage` against the three
  configured browser accounts, one of them answered `available: true, session_pct: 0,
  has_weekly: false, weekly_pct: 0` — while the upstream document for that account carried
  `five_hour: null` and `seven_day: null`. The `or 0` in `_fetch_org_usage`
  (`gui/workers/usage.py`) turns *no figure* into *zero consumed*, and `update_usage_bars` then
  paints an empty bar, which is the most confident mark on the strip.
- **the direction it fails in:** reassuring. A quota nobody could measure reads as a quota nobody
  has spent, on the account most likely to be the one in trouble.
- **fixed when:** an account whose window the upstream did not fill renders a mark that says so
  rather than an empty bar, and a test drives `_fetch_org_usage` with a null-window document and
  asserts the two states are distinguishable. The headless module already keeps them apart
  (`OUTCOME_UNMEASURED` in `lib/set_orch/usage/client.py`); the GUI's own mapping does not.

> **Renumbered on 2026-08-27, and the reason is rule 3 above happening again.**
> Five entries were written on a branch whose local copy of this file ended at
> **B-82**, so they were issued **B-83 … B-87**. The remote had meanwhile issued
> B-83 … B-92 to entirely different defects (an executable-bit file view, a
> checkout-confined file view, link-shape filtering, a token cleaner, a directory
> view, a binary refusal). Two sets of handles, ten collisions.
>
> The five are renumbered here to **B-93 … B-97**. The remote's numbers keep
> theirs, because they were pushed first and are the ones anybody else can have
> read. What cannot be fixed by editing this file is that three commit messages
> quote the OLD numbers, so the mapping is recorded rather than left to be
> reconstructed:
>
> | commit | says | means |
> |---|---|---|
> | `13362e5a` | B-83, B-84, B-85 | **B-93, B-94, B-95** |
> | `0696d074` | B-86, B-87 | **B-96, B-97** |
> | `c0c1201b` | B-86, B-87 | **B-96, B-97** |
>
> The lesson is narrower than "measure the file": the file was measured. It was
> measured on a branch that had not fetched, so the measurement was of a stale
> corpus — which is the same shape as measuring a proxy instead of the thing.
> **Allocate a number after fetching, not after reading.**

### B-99 — the checkout guard blocks a merge commit and prints a remedy git itself refuses

- **state:** fixed — `3bbc7ef6`.
- **reported:** 2026-08-27 by this session, hitting it while committing a merge.
- **measured:** `git merge origin/main` staged 60 paths — none of them staged by
  any session, all of them put there by the merge — and the guard read the whole
  set as another session's work:

  ```
  BLOCKED by set-hook-checkout-guard — this commit would carry work another
  session in this checkout is holding.
      git commit -- <path> <path> ...
  $ git commit -m x -- base.txt
  fatal: cannot do a partial commit during a merge.
  ```

- **which way it fails:** it is the shape that gets a guard bypassed rather than
  obeyed. The refusal is correct-looking, and the only command it offers is one
  git rejects, so the sole way forward is `--no-verify` — and a guard people learn
  to `--no-verify` past is worse than an absent one, because it still reports that
  it is holding. The blindness is not about merges specifically: the guard reasons
  about *who staged a path*, and a merge stages paths with no session behind them.
- **fixed when:** a merge, cherry-pick or revert commit passes, a pathspec-less
  commit over a foreign staged path in the same repository is still refused once
  the merge is finished, and git's own refusal of the partial commit is asserted
  rather than assumed. All three held in `tests/unit/test_checkout_guard.py`;
  both mutation directions (removing the exemption, making it unconditional) fail
  the suite.

### B-98 — a fleet payload test's fake agent lacks `session_log`, so the whole payload builder raises

- **state:** open
- **reported:** 2026-08-27 by this session, while merging `origin/main`.
- **measured:** on `origin/main` **alone**, in a detached worktree with nothing of
  this session's work in it:

  ```
  $ PYTHONPATH=lib:modules/web/src:modules/example/src python3.12 -m pytest \
      tests/unit/test_fleet_discovery.py::test_a_recorded_origin_outranks_ancestry_and_says_which_it_is -q
  FAILED  ...  AttributeError: '_A' object has no attribute 'session_log'
  lib/set_orch/api/fleet.py:114  in _cache_payload:  heat = read_cache_heat(agent.session_log)
  ```

  `_cache_payload` is new (`9437605d`); the test's local `_A` fake predates it and
  was never extended, so `_agent_payload` raises before reaching the assertion.
- **which way it fails:** it is loud in the suite and silent about its subject. The
  test's own claim — a recorded origin outranks ancestry — is now **unmeasured**,
  and has been since the cache-heat commit landed: a test that raises before its
  first assertion is a dead test, and a dead test that also reports red is the one
  people route around. Nothing else covers that precedence.
- **fixed when:** `_A` carries a `session_log` (or `_cache_payload` tolerates a fake
  that has none), the test passes, and mutating the origin precedence back to
  ancestry makes it fail again — i.e. it measures its subject rather than merely
  running.

### B-96 — a restored agent whose session gets claimed elsewhere stays alive as a record-less, log-less zombie

- **state:** open
- **reported:** 2026-08-27 by the user — *"restore nem mukodott probaltam fleet-ben uj
  sessionben restolreolni"* — with a screenshot showing the restored tile empty.
- **measured:** the owner log records the restore:

  ```
  21:29:15 fleet owner: started set-core-restored as set-agent-set-core-restored.scope
           (pid 9289), resumed session <S>
  ```

  Twenty-seven seconds later a SECOND process (pid 9467) claimed the same session
  `<S>` — the user's own terminal resuming it. The loser is pid 9289, and hours
  later it is still there:

  ```
  $ ps -p 9289 -o args=
  claude --dangerously-skip-permissions --resume <S>
  $ ls ~/.claude/sessions/9289.json      ->  does not exist
  ```

  So it holds a pty, appears in `/api/fleet/agents` as an agent with
  `session_id = null`, shows *"the log is readable and holds no conversation"*,
  and the roster records it as `no-session:<project>/pid-9289` with
  `not_resumable_reason: "no session id was ever recorded for this agent"` —
  **un-restorable for ever.**
- **the guard is NOT broken, and that is the point.** `owner._refuse_if_the_session_is_running`
  was verified working the same day: recovering a session held by a live probe agent
  was refused with the right message. The check runs BEFORE the start, and the
  collision happens after it. Time-of-check to time-of-use, on a window the
  framework does not own — the other claimant is a human's terminal.
- **which way it fails:** silently, and it accumulates. Nothing errors, the restore
  reports `started`, and the fleet gains an agent that can never be recovered and
  never says why. Two live processes on one session is the design's own §6.1
  failure, reached around the guard rather than through it.
- **fixed when:** a restored agent that has not registered a session record within a
  bounded window is reported as such on its tile and offered for stopping — and
  the roster does not record a `no-session:` entry for a pid the framework itself
  started with a KNOWN session id. Note the second half: the framework passed
  `--resume <S>`, so it knows what that agent was meant to be, and writing
  `no-session` throws away a fact it already had.

### B-97 — the restore panel prints the current offer and the last result side by side, so they contradict each other

- **state:** open
- **reported:** 2026-08-27 by the user, same screenshot as B-86.
- **measured:** the header reads, on one line:

  ```
  Restore 0 of 1 - 1 cannot be resumed        All 1 restored.
  ```

  `web/src/lib/fleetRoster.ts:238` builds the first from the CURRENT roster
  (`restorable = resumable && !running`), and `:149` builds the second from the
  RESULT of the last restore call. Two answers to two different questions at two
  different times, rendered adjacent with nothing marking either.
- **which way it fails:** the reader believes the more reassuring one. "All 1
  restored" is what a person takes away, while the agent it refers to is the empty
  tile below it. Same class as a deprecated value sitting beside its replacement —
  the one the ui-quality rule was written after.
- **fixed when:** the result carries its own time or is visibly a past act, and the
  offer is not readable as a statement about it. A screenshot of the same state
  shows a reader which is which without being told.

### B-94 — `sac agents --json` prints the human listing, so the fleet reads "the bus could not be asked who exists"

- **state:** open
- **reported:** 2026-08-27 by this session, from the fleet screen during the visual
  check of the `macos-fleet-discovery` change. Not that change's defect: it is a
  flag on an external CLI, not a process fact.
- **measured:** `instruct` shells out for the bus roster and parses stdout as JSON.
  The service log carries, on every listing:

  ```
  [WARNING] set_orch.fleet.instruct: fleet instruct: the bus roster did not parse:
            Expecting value: line 1 column 1 (char 0)
  ```

  Run by hand, `sac agents --json` writes the **human** listing — aligned columns,
  tree glyphs, prose — and exits 0. There is no JSON on stdout to parse. (The
  output names third-party projects, so it is described here by shape and not
  quoted; see External Project Confidentiality.)
- **what it costs on the screen:** the agent tile shows *"we could not ask what
  this agent says about itself"* and *"no input: the messaging bus could not be
  asked who exists"* for an agent whose seat is in fact enrolled. False absence,
  and the panel offers enrolment for something already enrolled.
- **which way it fails:** safe in that nothing is acted on, useless in that the
  state can never clear. Same shape as a permanent "undeterminable".
- **fixed when:** with a live enrolled seat, the fleet listing reports the agent as
  instructable and the WARNING stops appearing. Decide first WHERE: if the CLI is
  meant to honour `--json`, that is its bug; if the framework is calling a flag
  that never existed, the caller is wrong and should say so rather than warn.

### B-95 — the dashboard's stderr log is unbounded and had reached 1.47 GB

- **state:** open
- **reported:** 2026-08-27 by this session, while looking for the cause of B-84.
- **measured:**

  ```
  -rw-r--r--  1 <user> staff  1472625386  ~/Library/Logs/set-core/set-web.err
  ```

  1.47 GB, and the tail is DEBUG-level: one `module_install: no project
  declaration` and one `fleet capabilities: 4 checked` line per poll, plus a
  `watchfiles: rust notify timeout, continuing` roughly once a second. The launchd
  plist redirects stderr to a fixed path with no rotation and no size cap.
- **which way it fails:** silently, and then all at once. Nothing degrades until
  the disk does, and the log carries working directories and project names, so it
  is also a growing pile of exactly the content the confidentiality rule says must
  not accumulate where it can leave the machine.
- **fixed when:** the service's stderr is bounded — rotated, size-capped, or the
  per-poll DEBUG lines demoted — and a fresh run over an hour grows the file by a
  bounded amount that somebody has actually measured.

### B-93 — a waiter started through the `sac` PATH symlink is invisible to the waiters panel

- **state:** open
- **reported:** 2026-08-27 by this session, while capturing a real waiter as a
  baseline for the `macos-fleet-discovery` change. Not a task in that change: the
  matcher is platform-independent and the change only moves where process facts
  come from.
- **measured:** `instruct.py:_is_waiter_argv` requires `argv[1].endswith("sac.mjs")`.
  A waiter started as documented in the tool's own help (`sac wait <room>`) runs as:

  ```
  $ ps -p 47091 -o pid=,args=
  47091 node /opt/homebrew/bin/sac wait scratch-portcheck

  >>> instruct._is_waiter_argv(['node','/opt/homebrew/bin/sac','wait','scratch-portcheck'])
  False
  >>> instruct.live_waiters()          # while that waiter is alive
  []
  ```

  `argv[1]` is the PATH symlink, which has no extension. The installed form —
  `<node> <prefix>/bin/sac.mjs wait <rooms>`, baked in by `sac install` — does end
  in `sac.mjs` and IS matched, which is why the panel works at all and why this
  went unnoticed.
- **the narrower statement, because the wider one is wrong:** the panel is not
  blind to waiters. It is blind to waiters a human started by typing the command
  the help text prints. Both forms run the same script.
- **which way it fails:** false absence. A live waiter is reported as no waiter, so
  the panel invites installing one that is already running, and `remove_waiter`
  refuses that pid with *"this pid is not a waiter process"* — a true-sounding
  reason that is not the real one.
- **fixed when:** with a waiter started as `sac wait <room>`, `live_waiters()`
  returns it, and a shell whose command line merely contains the word still does
  not match. Resolve the symlink, or test the script rather than the spelling of
  the path — the identity is the file that runs, not the name it was reached by.

### B-92 — the project header's icon buttons align on the BASELINE, so one of them sits 8 px high

- **state:** closed as no-longer-reproducible — the CAUSE was removed by `fa6d4162`, not by a
  fix aimed at this. Kept because the structure that produced it is still there.
- **reported:** 2026-08-27 by the user, with a screenshot circling the file-view icon in the
  project header — *"fejlécben a file ikon missalligned"*.
- **measured:** on the bundle the user was looking at (`540349b2`), in Chromium:
  `[data-fleet-files-open] svg` top **60**, `[data-fleet-columns] svg` top **68** — the file
  icon sat **8 px** above the four layout glyphs beside it. The row is
  `flex items-baseline`, and a `<button>` whose only child is an SVG has no text baseline, so
  it aligns differently from the `<span class="flex">` the column glyphs live in. What made
  the difference visible was the row's other content: a text label (`layout`) and a two-line
  block, both of which put the row's baseline somewhere neither icon could meet.
- **why it no longer shows:** `fa6d4162` (a parallel session, converting the header to icons
  and numbers) removed the `layout` label. Measured after it, same page: delta **0**, and in
  the rendered pixels the ink of every icon in that row centres on the same row — folder-tree
  47..54, the glyphs 46..55, midpoint 50.5 for both.
- **what is NOT fixed:** the row is still `items-baseline` and the file button is still a
  text-less flex item of it. Any text put back into that row can reproduce this. An isolated
  rig rebuilt from the same classes did NOT reproduce it, so the exact trigger is a
  combination of that row's contents rather than the label alone — which is why this is
  recorded rather than "fixed" with a change nobody can prove.
- **fixed when:** the header's icon controls sit in one `items-center` group, so their
  alignment to each other does not depend on what text shares the row.

### B-91 — a rename test asserts a `carried` dict that gained a key three commits ago
- **state:** open
- **reported:** 2026-08-27 by this session, hit while adding the fleet tab's cache
  field. Not caused by that work — see below.
- **measured:** `tests/unit/test_fleet_api.py::test_a_rename_carries_the_record_and_the_layout`
  asserts `answer["carried"] == {"record": 1, "docked": 1, "splits": 1}`; the
  route now also returns `agent_order`, so the equality fails. Confirmed
  pre-existing by running that one test against `git show HEAD:lib/set_orch/api/fleet.py`
  copied over the working file — it fails identically, and the working diff at the
  time touched only `_cache_payload` and its two call sites.
- **cause:** `4ecac3a5` (agent tabs became hand-orderable) added `agent_order` to
  the rename's `carried` report without updating the assertion that enumerates it.
  The test uses `==` on the whole dict, so a fourth carried document is a failure
  rather than a pass — which is the right choice for a test about *what a rename
  carries*, and means the assertion is simply out of date.
- **what would prove it fixed:** the assertion names all four carried documents
  and the test passes; and a fifth carried document still fails it, so the
  equality keeps doing its job.
- **why it matters more than one red test:** the fleet unit file is where the
  confidentiality guard lives (`test_the_session_record_never_reaches_the_payload`).
  A file that is already red is a file where the next red goes unnoticed.

### B-89 — the desktop guard measures the PERMISSION BIT, but what runs a file is the MIME handler

- **state:** CLOSED 2026-08-27 by `38a534c6`
- **reported:** 2026-08-27 by the user — *"ami necces továbbra is tool open pl xdg"* — and
  measured the same hour.
- **measured:** `desktop.py:114` refuses a path when `os.access(target, os.X_OK)`. That is a
  proxy for "would this run", and the thing itself is the desktop's file association. On this
  machine, with a 644 file and no executable bit anywhere:

  ```
  harmless.jar    guard: ÁTENGEDI  →  handler: openjdk-7-java.desktop
  harmless.py     guard: ÁTENGEDI  →  handler: org.gnome.gedit.desktop
  harmless.html   guard: ÁTENGEDI  →  handler: google-chrome.desktop
  ```

  A `.jar` is data by permission and a program by association — `xdg-open` hands it to a JVM
  that executes it. `.appimage`, `.run`, `.jnlp`, `.msi` and a macro-carrying office document
  are the same shape. `.html` is milder but not nothing: it opens at a `file://` origin, which
  can read local files. The `.desktop` suffix is refused by name, which shows the author
  already knew the class — the list was just one item long.

  Scale, from the same 30-transcript corpus: after the pending change routes everything it
  can into the internal viewer, **218 distinct tokens still reach `xdg-open`**, and 10 of them
  carry a suffix whose handler runs or actively interprets the content.

  The fail direction is the reason this is filed rather than noted: the guard reads as
  complete (*"executable files are not opened"*), and a reader checking it will conclude the
  route is safe. It is safe against one carrier out of several.
- **fixed when:** a 644 `.jar` is refused by `refusal()` with a reason naming the association
  rather than the bit, and a test asserts the refusal for a file with NO executable bit set.
- **taken up as tasks 4b.1–4b.6 of `terminal-links-and-typed-file-view`** (2026-08-27,
  `89663af7`), with a `desktop-open` spec delta. Deliberately not a change of its own: that
  change rewrites what reaches this endpoint, and shipping it beside *"the desktop guards are
  unchanged"* would leave a completeness claim standing over this hole.
- **closed with evidence, `38a534c6`:** `refusal()` is restated by the ACT. A 644 `.jar`,
  `.appimage`, `.run`, `.jnlp`, `.msi`, an installer package and a macro-ENABLED office
  document are refused with a reason naming the association; `.html`, `.htm` and `.xhtml` are
  refused as a local page that can read this machine's files. The suffix rules run BEFORE the
  bit, so a `.jar` that also carries `+x` still names the association — the bit would send the
  reader to `chmod`, which fixes nothing. Held by four tests, and each one goes red under a
  mutation that removes its rule (the empty list, the missing `.html`, the bit check moved
  first, an over-wide list that would catch `.docx`).
- **what it did NOT become, stated because the list invites it:** `.py` stays allowed. Its
  handler in the same measurement was an editor, so the class is *"a file whose handler runs
  it"*, not *"a file some program understands"*. `.svg` stays allowed too — an image that
  opened before this change must still open, and the widening is a widening of refusals, not
  a place to add ones nobody measured.
- **the list is a FLOOR.** Associations are per-machine and per-user; the guard asks the local
  desktop nothing, and a test removes its access to `subprocess` and `shutil.which` to hold
  that. Same input, same verdict, on every machine — which is also the only way it is
  testable at all.

### B-83 — a text file with the executable bit set opens NOWHERE

- **state:** CLOSED 2026-08-27 by `89cca954` + `2579f8aa`
- **reported:** 2026-08-27 by the user, ctrl-clicking a shell script in a fleet terminal —
  screenshot showing `could not open <project>/scripts/gates/check-ko-log.sh: executable
  files are not opened`.
- **measured:** `desktop.py:114` refuses an executable, and that refusal is CORRECT — the
  route it guards is `xdg-open`, which would *run* the file. The defect is that the token
  reached that route at all: `terminalTarget` (`fleetFiles.ts:419`) hands anything the file
  view did not claim to the desktop, and the file view never claims a path outside the
  agent's own checkout. Over 30 session transcripts, **12 distinct tokens** named an existing
  file that is plain UTF-8 text AND carries `+x` — every one of them refused at both ends.
  The internal viewer only ever READS, so the executable bit is irrelevant to it.
- **fixed when:** a `.sh`, `.mjs` or `.cjs` inside a known project opens in the file view on
  ctrl-click, and `desktop.py:114` is still refusing the same path.

- **closed with evidence, SEEN on the live screen 2026-08-27:** ctrl-clicking
  `benchmark/evaluator/collect-results.sh` — mode 755 — in a fleet terminal opened it in the
  internal editor, syntax-highlighted, with the structure pane expanded to it. The endpoint
  no longer consults the executable bit at all (`files.py:read_file`), because reading
  returns bytes and starts nothing; the guard that refuses to RUN a file stays on the desktop
  route, where it belongs, and was widened rather than relaxed (see `B-89`).

### B-84 — the file view is confined to the agent's own checkout, so a file of another known project goes to the desktop

- **state:** CLOSED 2026-08-27 by `2579f8aa` + `00d11279`
- **reported:** 2026-08-27 by this session, while measuring B-83.
- **measured:** `terminalTarget` resolves against ONE base (`cwd || root`) and consults ONE
  listing. Anything else falls through to the desktop. Over 30 transcripts, of the 823
  distinct tokens that reached the desktop route and name an existing path,
  **125 are text files sitting under a registered project root** — the backend
  (`files.py:_known_root`) would serve every one of them, because it accepts any registered
  project or a worktree of one. The common shape is a worktree agent printing an absolute
  path into the MAIN checkout. A further 204 text files are outside every registered root
  (`/tmp/…/scratchpad`, `~/.local/share`, `~/.claude`) — those legitimately stay a desktop
  hand-over unless the roots are widened, which is a separate decision.
- **fixed when:** a token naming a file under any registered project (or a worktree of one)
  opens in the file view, whichever checkout the agent is standing in.

- **closed with evidence, SEEN on the live screen 2026-08-27:** an absolute path into a
  SECOND registered project, ctrl-clicked in a set-core terminal, opened in the panel — and
  the panel header read `files set-core · set-agent-comm · README.md`, naming the checkout it
  was reading. The payload now ships each project's servable checkouts, derived from the same
  verdict the file endpoints apply, so the browser routes without asking the server about any
  path.

### B-85 — the absolute branch applies no shape filter, so every `/word` token becomes a link that fails on click

- **state:** CLOSED 2026-08-27 by `2579f8aa`
- **reported:** 2026-08-27 by this session, measuring the recogniser against real output.
- **measured:** `desktopReference` returns immediately for anything starting with `/`
  (`fleetFiles.ts:~330`) — `looksLikePath` guards the RELATIVE branch only. Over 30
  transcripts: **395 distinct single-segment absolute tokens, 1464 occurrences**, none of
  which is a filesystem path — a web app's routes, this framework's own slash commands
  (`/opsx:ff`, `/dd`), and component names. Each is underlined and answers
  `no such file or directory` when activated. Fail direction: it teaches the reader that
  underlines in a terminal are unreliable, which costs the real links too.
- **fixed when:** `/opsx:ff` and a single-segment route are plain text, while
  `/home/<user>/x/y.ts` and `/tmp/run.log` still link.

- **closed with evidence:** over the same 30-transcript corpus, the **425** single-segment
  absolute tokens that were underlined broken links are **0** — not one is still drawn as a
  link. They are recognised at LOW confidence instead of dropped, so `/tmp` and
  `~/bin/mytool` stay reachable on a held modifier while drawing nothing. SEEN on the live
  screen 2026-08-27: on one row, `openspec/changes/<name>/` underlined and `/opsx:ff` beside
  it plain.

### B-86 — the token cleaner does not survive markdown, table cells, or `~`

- **state:** CLOSED 2026-08-27 by `2579f8aa`
- **reported:** 2026-08-27 by this session.
- **measured:** `unwrap` strips `([<'"` + backtick at the head and `)]>,.;:'"` + backtick at
  the tail — not `*`, `|`, `{`, `}`. Of **249 distinct tokens that name a file which EXISTS
  and were nonetheless rendered as plain text**, the causes are: **121** leftover markup
  (``**`path`**`` bold, `` `path` `` inside bold, `path.md:12:|` from a table row),
  **86** a directory, **21** a `~/…` path (the tilde is not in `looksLikePath`'s character
  class and is never expanded), **15** a real file the listing does not carry because it is
  gitignored, **5** a non-ASCII filename. Agents write markdown constantly, so this is the
  single largest source of missed links.
- **fixed when:** ``**`src/app.ts`**``, `docs/x.md:12:|` and `~/.claude/CLAUDE.md` all link
  to the same file a bare token does.

- **closed with evidence:** the single destructive strip is now a CANDIDATE LIST — the token
  as written plus each progressively unwrapped variant — and the listing is consulted before
  any candidate is allowed to place on its shape. Missed links over the corpus: **252 → 72**.
  A `~/` token is expanded against the home the SERVER sends; with no home supplied it stays
  text, because a browser guessing a home links to somebody else's file.

### B-87 — a directory cannot be opened in the file view at all

- **state:** CLOSED 2026-08-27 by `00d11279`
- **reported:** 2026-08-27 by this session.
- **measured:** the listing endpoint serves FILES, so no directory is ever in the known set,
  and the panel has no notion of "reveal this directory". Every directory therefore reaches
  `xdg-open`, which opens a desktop file manager beside the dashboard. Over 30 transcripts:
  **431 distinct directory tokens, 209 of them under a registered project root** — where the
  panel's own structure pane could expand and scroll to them instead.
- **fixed when:** ctrl-clicking `openspec/changes/<name>/` expands that node in the structure
  pane rather than opening a file manager.

- **closed with evidence, SEEN on the live screen 2026-08-27:** ctrl-clicking
  `openspec/changes/terminal-links-and-typed-file-view/` expanded `openspec` →
  `openspec/changes` → that node, scrolled it into view and marked it, and opened NO file —
  the editor pane still read *pick a file from the structure*. A reveal that finds nothing
  says so rather than doing nothing silently.

### B-90 — copying the fleet screen carries every visually-hidden sentence with it

- **state:** closed (this commit).
- **reported:** 2026-08-27 by the user, who pasted a Ctrl+C of the fleet terminal panel into
  the chat: what arrived was 15 lines of tile-control explanations — *put this panel on the
  left — it takes its space out of the grid*, *stop the agent — a separate, explicit act* —
  none of which is on the screen, each preceded by the `￼` an SVG leaves behind.
- **measured:** in Chromium against the running dashboard, selecting `[data-fleet-terminal-header]`
  and reading `getSelection().toString()` yielded **668 characters, of which 4 were visible**
  (`live`). The carrier is `sr-only`, which only CLIPS the text to a 1px box — it stays
  selectable. 20 such spans render on the fleet screen; setting `user-select: none` on the 8
  in that header took the same selection to 4.
- **fixed when:** the same selection yields the visible text alone while the sentence stays in
  the DOM and in the accessible name. Verified after the fix, same page, same range: **4
  characters, `live`**, and over the whole document 0 of 20 hidden sentences appear in a
  full-page selection. `SrOnly` (`web/src/components/SrOnly.tsx`) is now the only way this
  screen renders hidden text; `tests/unit/srOnlyNotCopied.test.tsx` fails on a hand-written
  `sr-only` span, and `tests/e2e/fleet-terminal.spec.ts` makes the browser measurement.

### B-88 — a binary file has no view, only a refusal

- **state:** CLOSED 2026-08-27 by `89cca954`
- **reported:** 2026-08-27 by the user — *"binárisra pedig képnézegetőt kellene csinálni,
  mime type szerint"*.
- **measured:** `files.py:395` answers `415 not a text file` for anything that is not UTF-8,
  and `FleetFileView` renders that as a sentence. Screenshots are the case that matters:
  agents write them constantly and print the path. Over 30 transcripts the desktop route
  received **59 existing binary files**, 5 of them PNG. `MAX_BYTES` is 2 MiB, which a
  full-page screenshot can exceed — the size refusal is separate from the type refusal and
  must stay honest about which one fired.
- **fixed when:** a PNG an agent printed opens as an image in the same panel, and a
  non-renderable binary states its type and size rather than "not a text file".

- **closed with evidence, SEEN on the live screen 2026-08-27:** `assets/icon.png` opened in
  the panel AS AN IMAGE, scaled to fit, stated as `image/png · 8.2 kB`, with no save control
  and a `blob:` source the panel built itself from bytes the server served as an attachment
  with `nosniff`. A PDF is named with its size and handed to the desktop rather than
  embedded — GitLab serves PDFs as downloads, Gitea's embedded viewer is blocked by its own
  `X-Frame-Options`, and a sandboxed frame may not render one at all.

### B-82 — the terminal replay ring buffer cuts at an arbitrary byte, so a tab switch can start mid-escape-sequence

- **state:** closed (`fba77d2c`) — the fix ships; it takes effect only when the owner
  service is restarted, which orphans every held agent, so WHEN that happens is the user's
  call and not this session's.
- **reported:** 2026-08-26 by the user, switching between agent tabs — *"még mindig van ilyen
  képernyő rajzolási hiba ha átváltok időnként. átméretezés megjavítja mindig"*, with a
  screenshot showing `55;1H` printed as literal text in the top-left corner of an otherwise
  near-empty terminal tile.
- **measured:** `ownerd.py:193-195` drops the head of the tail at a byte offset
  (`del tail[: len(tail) - self.tail_bytes]`), which is wherever 64 KiB happens to land. Asked
  of the live owner over its own socket, all 12 attached terminals:

  ```
  all 12 attached terminals:  tail_bytes = 65536, tail_truncated = True
  terminal A   head = b'[1B        \xe2\x94\x82 assis'   <- ESC gone, xterm prints "[1B"
  terminal B   head = b'1m2. A csatolm\xc3\xa1ny \xe2'     <- ESC[ gone, prints "1m2."
  terminal C   contains \x1b[55;1H — the exact sequence in the screenshot
  first ESC after the cut:  0-66 bytes away, mean 14.5, one ESC per 8-18 bytes
  ```

  Terminal C is the one in the report. The cut had landed between its `\x1b[` and its
  `55;1H`, so the cursor never moved and the parameters were drawn as text.
- **why it matters, and which way it fails:** the replay is honest about being truncated
  (`replay_truncated`), so the missing HEAD is a stated fact — but a decapitated escape
  sequence is not a missing screen, it is a WRONG one: the cursor stays where it was, the
  following output lands in the wrong place, and the tile looks broken rather than partial.
  It is distinct from B-16 and B-76, which are about a screen that is stale; this one is
  about a screen that was never well-formed. Resizing repairs it because the program repaints
  from scratch, which is why it *"always"* works and why nothing else does.
- **fixed when:** after a drop, the retained buffer begins at a sequence boundary. Measured
  cost of resynchronising forward to the first `ESC`: **at most 66 bytes** across the 12 live
  tails (mean 14.5, of 65 536 — under 0.1 %), so this is paid for. The check that goes from
  red to green: a unit test feeding a stream whose cut lands inside `ESC[55;1H` and asserting
  the replay does not begin with `55;1H`; and, live, none of the attached tails beginning
  with a decapitated sequence.

### B-81 — local absolute paths reach this public repository, and `set-leakscan` does not look for them

- **state:** open
- **reported:** 2026-08-26 by this session, while running the pre-push scan on a 20-commit range
- **measured:**

  ```
  set-leakscan                                    → clean (77 files, 11 consumer patterns)
  git grep -l "/home/<user>"                      → 2 tracked files
  git log <upstream> --format='%s%n%b' | grep -c  → 8 already-PUSHED commit messages
  ```

  So the scan passes while the local username and directory layout are already published —
  in the tree and in history. One further occurrence was caught by hand in an unpushed
  commit message and left alone (rewriting it would remove nothing that is not already out,
  and would rewrite another session's commits in a shared checkout).
- **why it matters, and which way it fails:** `release-safety.md` lists absolute local paths
  as check 4, and the tool that replaced the hand-run recipe does not implement it. A green
  scan therefore reads as "checked", which is the fail direction that makes a gate worse than
  none. The leak itself is mild — a username and a layout — but the pattern is the one the
  rule exists for.
- **fixed when:** `set-leakscan --list-patterns` names a `/home/<user>/` pattern; a staged
  file containing an absolute home path makes `set-leakscan --staged` exit non-zero; and the
  two tracked files are rewritten to relative or `<repo-root>`-prefixed paths. The already-
  pushed history is NOT in scope — scrubbing it is cleanup, not remediation, and it is a
  username, not a credential.

### B-79 — `set-web dashboard running at …:7400` is printed 66–82 s before anything listens on that port

- **state:** open
- **reported:** 2026-08-26 by this session, while trying to verify a UI change on the running dashboard
- **measured:** `lib/set_orch/cli.py:838` prints the line, and `server.run()` — which binds the
  socket — is at `lib/set_orch/cli.py:880`. Between them sits the whole lifespan startup (42
  projects, their watchers and detectors). Timed on the live service:

  ```
  11:25:26  systemd: Started SET Web Dashboard
  11:25:29  set-web dashboard running at http://0.0.0.0:7400
  11:26:51  port 7400 actually LISTENING   (82 s after the line, 85 s after start)
  ```

  During that window `curl` gets `Connection refused`, `ss -ltn` shows no socket, and
  `systemctl is-active` says `active`. The main thread sits in `futex_wait_queue`.
- **why it matters, and which way it fails:** the line is a **claim, not a measurement** — it is
  printed before the act it describes, so it is false for the entire window and there is nothing
  in the journal to correct it (`Uvicorn running on …` never reaches the journal at all —
  `journalctl --user -u set-web --since -7d | grep -c "Uvicorn running"` → **0**). An operator
  reading the log sees a healthy start and a dead port, which reads as a crash. It cost this
  session two restarts and about five minutes of diagnosis, and one of those restarts was a
  second 91-second outage of the user's dashboard.
- **fixed when:** the line is printed from a uvicorn startup callback — after the socket is
  bound — or replaced with two lines, *starting* before and *listening on* after, and uvicorn's
  own startup log reaches the journal. Held by a test that asserts the "running at" string is not
  emitted before the port accepts a connection.

### B-73 — a CRASHED leakscan is reported to the operator as "this push would publish content that must not leave"

- **state:** open — the crash itself is fixed (`c3fdb91d`); the hook's wrong REASON is not
- **reported:** 2026-08-24 by this session, while trying to push
- **measured:** `set-leakscan` died with `FileNotFoundError: 'gh'` (an optional tool, absent on
  this machine). `bin/set-hook-leakscan:106` branches on `returncode == 0` alone, so the
  non-zero *crash* took the same path as a real finding and printed:

  ```
  BLOCKED by set-hook-leakscan — this push would publish content that must
  not leave the repository (repository: …)
  <the Python traceback>
  ```

- **why it matters, and which way it fails:** the *blocking* is right — a gate that cannot run
  must not report clean, and the hook's own comment says so. The *sentence* is false: nothing
  was found, and the operator is sent to hunt a leak that does not exist. The traceback is
  printed underneath, so it is recoverable — but only by a reader who distrusts the headline.
  This is the false-value class: a claim the system no longer has evidence for, stated in the
  alarming direction next to the real reason.
- **fixed when:** a non-zero exit that produced no findings is reported as *"the scan could not
  run"* with the tool's stderr, and is distinguishable from *"the scan found something"* — both
  still exit 2. Held by a test that stubs `set-leakscan` to exit non-zero with a traceback on
  stderr and asserts the hook's message does NOT claim content would be published, alongside
  the positive control that a real finding still does.

### B-74 — two consumer project names are already PUBLIC in this repository's history

- **state:** open — the working tree is scrubbed (`35a12993`); the history is not
- **reported:** 2026-08-24 by this session, on the first push after the registry was populated
- **measured:** `set-leakscan` on the push range flagged
  `openspec/changes/archive/2026-08-24-projects-live-session-view/proposal.md:16`, which named
  two consumer projects in a parenthesis. `git log --oneline github/main -- <that file>` puts
  the content in **`cb1bad62`**, pushed to the PUBLIC GitHub repository the same day. So the
  scrub commit removes it from the tree and from nothing else.
- **why it matters, and which way it fails:** the same B-72 mechanism with the timing reversed
  — the text was written while the registry was empty, so no gate could have caught it, and it
  became a finding only once the names were registered. Two lines above it the same paragraph
  says *"a consumer project"* correctly, which is the tell: this was a slipped enumeration, not
  a misunderstanding, and enumerations are exactly what a name-based scanner exists for.
- **fixed when:** the user decides. Removing it means rewriting published history on a public
  repository, which also invalidates the clone on the other machine — that is their call, not a
  session's. `release-safety.md` has the procedure and its traps (the backup tag gets rewritten
  too). Until then this entry is the record that the exposure is known and deliberate.

### B-75 — `CLAUDE.md` sends every new session to a file that does not exist

- **state:** open
- **reported:** 2026-08-24 by this session, looking for the web build command
- **measured:** `CLAUDE.md:472` — *"See [START.md](START.md) for application startup commands
  (install, dev server, database, tests)"*. `ls START.md` → `No such file or directory`.
- **why it matters, and which way it fails:** it fails by sending a reader somewhere empty at
  the exact moment they need the answer, and the instructions it promises are not trivial ones
  — this repo's web build needs a Node the system default is too old for (`v18.19.1` here;
  the tooling needs the nvm `v24.15.0`), and `pnpm test:unit` aborts on an unapproved esbuild
  build script. A session that guesses instead gets `npx` pulling an unrelated vitest, which is
  what happened here.
- **fixed when:** either `START.md` exists and names the interpreter and the package manager,
  or the reference is removed from `CLAUDE.md`. Held by nothing automated today; the cheap
  check is that every relative link in `CLAUDE.md` resolves to a file that exists.

### B-72 — the leakscan's consumer-name check was passing on an EMPTY pattern list, and a leak was already in the tree

- **state:** partly closed — one of four findings is scrubbed (this file); three remain
- **reported:** 2026-08-24 by this session, the moment the registry stopped being empty
- **measured:** `set-leakscan` resolves its consumer-name list at run time from
  `~/.config/set-core/projects.json`. That file held `{"default":null,"projects":{}}` and had
  not been written since May, so the list was **empty** and every scan returned clean:

  ```
  before:  ✔ set-leakscan: clean (…, remote unknown)          # 0 consumer patterns
  after:   ✖ set-leakscan: 4 finding(s) in 5270 scanned file(s)
             consumer-name (3) [BLOCKS]        — 3 tracked files
             consumer-name:commit-message (1)  — 1 commit in history
  ```

  Nothing about the repository changed between the two runs. The only change was that
  eight projects were registered, which is what gives the scanner its patterns.
- **why it matters, and which way it fails:** it fails **clean**, which is the one direction
  a leak scanner must never fail in. A green scan on an empty pattern list is
  indistinguishable from a green scan on a real one — no count was printed, no warning that
  the list was empty, and this repository is public. `release-safety.md` already states the
  general form of this — *"a check whose input list has to be reconstructed by hand is a
  check that never runs"* — and this is that sentence with the manual step automated and the
  list still empty. The `set-hook-leakscan` PreToolUse gate and the `pre-push` hook both
  inherit the blindness, so BOTH gates were passing everything.
- **fixed when:** two things, and the first is the one that generalises:
  1. a scan with **zero** consumer patterns does not report `clean` — it reports that it
     could not check (the same distinction the fleet draws between a gap and a zero). Held
     by a test that runs the scanner against an empty registry and asserts a non-clean,
     non-blocking "unmeasured" verdict, with the positive control that a populated registry
     still reports clean on a clean tree.
  2. the three remaining tracked findings are scrubbed and the commit message is rewritten,
     verified by `set-leakscan --tree` returning clean with a non-zero pattern count.

### B-71 — `set-project init --dry-run` WRITES the project registry, and can silently change the default project

- **state:** open
- **reported:** 2026-08-24 by this session, on the first dry-run of the day — the run was a
  preview taken precisely because the rule book requires one before touching a project tree
- **measured:** the registry was empty and untouched since May:

  ```
  $ cat ~/.config/set-core/projects.json
  {"default":null,"projects":{}}
  $ stat -c '%y' ~/.config/set-core/projects.json
  2026-05-14 17:33 …
  ```

  One `set-project init --dry-run`, run inside a project directory, later:

  ```
  $ cat ~/.config/set-core/projects.json
  {"default": "<project>", "projects": {"<project>": {"path": "…", "addedAt": "2026-08-24T12:16:54Z"}}}
  ```

  The write is `bin/set-project:975-985` — the `jq '.projects[$name] = …'` block and the
  `json_set "$CONFIG_FILE" ".default"` that follows it. Neither is inside a `DRY_RUN` guard,
  while every write into the project tree below them is. The tree itself was clean
  afterwards (`git status --porcelain` unchanged), which is what makes this hard to see.
- **why it matters, and which way it fails:** it fails by mutating state a preview promised
  not to mutate, and the second write is worse than the first — registering a project is at
  least what `init` is for, but **setting it as the DEFAULT** changes which project every
  other tool operates on when none is named. A user previewing a deploy has no reason to
  expect either.

  It also invalidates a completeness claim already written down. `CLAUDE.md` records the
  dry-run as *"proven not to write in preview"*, on the evidence of a sha256 snapshot of
  **2477 files any deploy path can reach**, before and after, zero bytes changed. That
  snapshot covers the project tree. The registry is outside it, so the measurement was
  structurally blind to the one write that happened — a proxy measured instead of the thing,
  and the proxy said what the reader wanted to hear.
- **fixed when:** a `--dry-run` init prints `Would register '<name>'` and
  `Would set '<name>' as the default project`, and `~/.config/set-core/projects.json` is
  byte-identical before and after. Held by a test that snapshots the registry file's sha256
  around a dry-run init of an unregistered repo and asserts equality — with the positive
  control that a real init of the same repo does change it.

### B-77 — a lazy chunk that a redeploy removed leaves `loading the editor…` on screen for ever

- **state:** closed (`133a1e1c`) for the file view; **the same shape is still open at four other lazy
  imports** — see *what is NOT fixed* below. Numbered after checking `origin/main` as well as
  the local file, which is the lesson B-76 carries.
- **reported:** 2026-08-24 by the user — *"hiba file betöltéskor fleet file editor nézeten"* —
  with a screenshot whose devtools panel is the actual evidence, and that is the tell: a
  reader who has to open devtools to learn that nothing is loading is looking at a screen
  that is lying calmly.
- **measured:** four console lines, of which the third names the mechanism:

  ```
  GET /assets/index-C41P94E2.js        404 (Not Found)
  GET /assets/monacoLocal-DhsFH-Aq.js  404 (Not Found)
  Uncaught (in promise) TypeError: Failed to fetch dynamically imported module:
      http://localhost:7400/assets/index-C41P94E2.js
  ```

  The page was running `index-DIYHZ1ow.js`, a build that had been replaced twice while the
  tab stayed open. Vite hashes every chunk by content, so a redeploy deletes the exact
  filenames the running page knows; `curl -o /dev/null -w '%{http_code}'` against all four
  confirmed 404 for each. `FleetFileView.tsx:149` awaited `Promise.all([import(…), import(…)])`
  with **no catch**, so the rejection escaped as an unhandled promise, `ready` stayed `false`,
  and the `ready ? <Editor/> : loading the editor…` ternary rendered the second branch for ever.
- **why it matters, and which way it fails:** in the silent direction, and on a screen with no
  other symptom — the tree lists fine, the file name is in the header, the panel simply never
  fills. The reader cannot tell it apart from a slow load. It is also self-inflicted at exactly
  the wrong moment: the redeploy that breaks the open tab is the one that carries the fix the
  reader was waiting for.
- **fixed:** the import is caught, and the message is a MEASUREMENT rather than a guess.
  Printing *"the dashboard was updated — reload"* on any chunk failure would be wrong: the same
  rejection is what an offline tab or a dead server produces, and a reload cannot help there.
  So `web/src/lib/buildFreshness.ts` fetches `/index.html` with `cache: 'no-store'` and asks
  whether it still names **this** page's entry script. Only a `false` licenses the word
  *updated* and the reload control; everything else — including *cannot be answered* — shows
  the underlying error with no button.
- **fixed when:** `web/tests/unit/buildFreshness.test.ts` (9) and
  `web/tests/unit/fleetFileViewEditorFailure.test.tsx` (3). Both directions are held: a served
  page that STILL names this build must not be reported as a redeploy, and an unrelated error
  must not even cost a round trip. Mutation-proven — dropping the `setEditorFailure` call turns
  all three surface tests red. 940 web tests green, `tsc -b` clean.
- **and it was LOOKED at** — `ui-quality.md`, 2026-08-24, by reproducing the redeploy rather
  than by mocking it: a tab was opened on the served build, the monaco chunk was renamed and
  `index.html` repointed at a different entry (a real 404 plus a real entry mismatch), then a
  file was clicked in that tab. The panel read *"the editor could not be loaded — the dashboard
  was updated while this page was open, so the part it just asked for is no longer on the
  server — reload the page"* with a `reload` control. `dist` was restored afterwards and every
  asset `index.html` names verified 200.
- ⚠ **what is NOT fixed, stated so a green suite does not imply it.** The same unguarded shape
  is at four more lazy imports: `FleetTerminal.tsx:248-252` (xterm — the most-used surface on
  this screen), `VoiceInput.tsx:57`, `Dashboard.tsx:18` (`lazy(() => import(…))`) and the graph
  panel behind it. Each fails the same silent way after a redeploy. `classifyLoadFailure` is
  written to be reused; wiring it is a task, not a redesign.

### B-76 — a re-attached terminal is never asked to repaint, so the status footer comes back partial

- ⚠ **renumbered 2026-08-24 from B-71, which a PARALLEL SESSION had already taken.** Rule 3
  says allocate by measuring the file, and that was done — `grep … | tail -1` on the local
  file said B-69. It was still wrong: another session held B-71 and B-72 in its own working
  tree and pushed them (`15b28571`) while this entry was being written. **Measuring a file
  measures one checkout, not the register**, and on a repository with parallel sessions those
  are different things. `git fetch && grep` on `origin/main` before allocating is the check
  that would have caught it; it costs one round trip. The commits below (`e07c2ad1`,
  `6ee3b348`) name this entry as B-71 in their subject and body.
- **state:** closed (`e07c2ad1`) — fix, tests and the visual check below
- **reported:** 2026-08-24 by the user, with a screenshot, switching between agent tabs on
  the fleet screen: *"ha valtas van agentek kozott akkor a render alul hianyosan renereli a
  status footert, de ha ujrarajzoltatom layout change miatt (elhuzom a layout hatart) akkor
  megjavul"* — and their own diagnosis, which was right: *"agent valtaskor ki kellene adni
  egy repaintet"*.
- **measured:** three places, and it is the third that closes the argument.
  - `lib/set_orch/fleet/ownerd.py:494` — the replay is `bytes(self._tails[label])`, a RING
    buffer, and the ack carries `replay_truncated` precisely because it can begin
    mid-stream. A tail that starts mid-stream is missing the cursor moves and erases that
    composed the screen before it, so what renders is honestly incomplete — and what goes
    missing is what was drawn last and least often: the bottom row.
  - `lib/set_orch/fleet/owner.py:406` — a resize is one `TIOCSWINSZ` and nothing else. Linux
    `tty_do_resize` compares the struct and returns BEFORE signalling when it is unchanged,
    so no `SIGWINCH` reaches the program and nothing repaints.
  - `web/src/components/FleetTerminal.tsx` — the B-16 comment ends *"if it matches there is
    nothing to repaint and nothing is stale"*. The first clause is true; the second does not
    follow, and it is the assumption the whole defect sits on. A tab switch is exactly the
    matching case: same tile, same box, same geometry — so `sendSize()` sent a size that
    changed nothing, and the truncated replay stayed on screen.
- **why the earlier fix did not cover it:** B-16 repaired the *order* of the two geometries,
  which is what makes the replay render at the width it was composed for. It cannot repair a
  replay that is INCOMPLETE, and it deliberately does nothing when the two geometries agree.
  Two defects on the same seam, and the first one's fix is what made the second visible.
- **fixed:** `settle()` now sends one row less immediately before the real size, so the
  second write always differs from the first and the program gets a `SIGWINCH` whether or not
  it processed the first. Unconditional rather than gated on `replay_truncated`: an
  unnecessary repaint costs a flicker nobody sees, a skipped one costs the defect back,
  silently, still looking like a terminal.
- **fixed when:** `tests/unit/fleetTerminalReplayGeometry.test.tsx` — *asks the program to
  repaint even when its size did not change* asserts the PAIR and its order, and *does not
  nudge a terminal that has no row to spare* holds the one-row floor. Mutation-proven:
  removing the `nudge()` call turns 6 of the 12 tests in that file red (measured 2026-08-24),
  so nothing there passes either way. **The visual half is DONE** — `ui-quality.md`, 2026-08-24 on the running
  dashboard at `http://localhost:7400/fleet`, nine agents as tabs: a busy agent's terminal
  was opened, another tab selected, then this one again. Both footer rows came back whole
  (`[web] web (main) | Opus 5 … | Ctx: 14 %` and the permissions row), and the context
  counter had MOVED across the switch — 141509 → 143660 tokens. That second number is what
  makes it a repaint rather than a lucky replay: a stale screen cannot show a newer number.

### B-69 — renaming a held agent kills the drain on its terminal, silently and then fatally
- **state:** open — the code is fixed and COMMITTED (`3411d907`), the running daemon is not.
  Re-measured 2026-08-24, and this is why the entry stays open rather than closing on the
  commit: `systemctl --user show set-agent-owner -p ExecMainStartTimestamp` says
  **Sat 2026-08-22 10:54:11 CEST**, while `3411d907` was authored 2026-08-23 16:22:27. A
  long-lived service holds the code it started with, so the defect is live right now on this
  machine. Closing it on the commit alone would have been the shipped-commit-is-not-a-
  running-system error, in the reassuring direction.
- **reported:** 2026-08-23 by the user — renamed a terminal on the fleet screen and
  *"since then I cannot type into it"*
- **measured:** `journalctl --user -u set-agent-owner`, six seconds apart:

  ```
  16:12:28  fleet owner: renamed <old> to <new> (unit set-agent-<old>.scope, pid … — unchanged)
  16:12:34  fleet owner: terminal of <old> reached EOF after 0 bytes
  ```

  Nothing had ended. `OwnerDaemon._attach_drain` installed the pty reader as
  `loop.add_reader(fd, self._drain, agent.label, fd)`, so the label was baked in at
  start; `AgentOwner.rename` re-keys the map, so the next read asked for a name nobody
  held, `owner.read` raised `OwnerError`, `_drain` caught it as an empty read — and an
  empty read is EOF, so it called `_detach_drain(fd)`. Behavioural proof against
  `HEAD` vs the fix, same input, a rename between the attach and the read:
  `detached: [7] | tail: b''` → `detached: [] | tail: b'after the rename'`.
- **why it matters, and which way it fails:** twice in the reassuring direction. The
  terminal goes SILENT rather than broken — keystrokes still reach the pty (`write` is
  by label and the new label resolves), they simply never echo, so it reads to the
  person as *I cannot type into it*. And an undrained pty fills after about a
  screenful, at which point the agent process BLOCKS on its own output: a rename whose
  entire promise is *the process is untouched* eventually stops it. `_rekey` moved
  every label-keyed store and looked complete; the reader in the event loop is not a
  store, which is the same shape as the fifth write path that was not a file.
- **fixed when:** `_drain` takes the fd only and asks `AgentOwner.label_for_fd(fd)`
  each time, and an `OwnerError` is no longer reported as EOF —
  `tests/unit/test_fleet_ownerd.py::test_a_rename_does_not_end_the_drain`. **Live only
  after `systemctl --user restart set-agent-owner`,** which drops every pty master this
  owner holds: the agents keep running in their scopes but become orphans, and each one
  costs a `recover` (stop + `--resume`) to get its terminal back. Until that restart,
  do not rename a terminal.

### B-70 — the leakscan hook blocks a LOCAL `git tag`, which is the safety net the scrub procedure requires

- ⚠ **renumbered 2026-08-24 from B-69, which was already taken.** Two entries carried
  that number for a day — the register's own rule 3, broken again — and BOTH are cited in
  commit messages: the rename defect above in `3411d907`'s body, this one in `c75706b0`'s
  subject (`bugs(B-69): a leakscan-hook …`). The earlier-written entry keeps the number, so
  that commit subject names this entry under its old handle and nothing else does.
- **state:** closed (`6ee3b348`) — `bin/set-hook-leakscan` now matches `push` only.
  ⚠ `c75706b0` (*"bugs(B-69): a leakscan-hook …"*) is the entry, NOT the fix: it touched one
  file, `openspec/bugs/README.md`, +25 lines. A commit subject in the form of a fix is one
  of the two places a defect is claimed done, and here the diff said otherwise —
  `git show --stat` cost seconds and is the only thing that separated them.
- **reported:** 2026-08-24 by this session, while clearing the 25 findings that were
  blocking a 112-commit push
- **measured:** `bin/set-hook-leakscan:29` — `PUBLISH_RX` is
  `git\s+(?:-[^\s]+\s+|--[^\s]+\s+)*(?:push|tag)(?:\s|$)`, so it fires on any `git tag`.
  The blocked command was `git tag leakscan-backup-20260824 HEAD && … && git filter-branch
  --msg-filter …` — a purely local backup tag followed by the message rewrite that FIXES the
  findings. Re-running the `filter-branch` half alone passed, which isolates the trigger to
  the `git tag`.
- **why it matters, and which way it fails:** it fails in the blocking direction, which is
  the safe one for leaks and the wrong one here — it stands in front of the repair. A local
  tag publishes nothing; only `git push --tags` (or an explicit refspec) does, and that form
  is already caught by the `push` half. Worse, `.claude/rules/release-safety.md` tells the
  operator to take a backup tag before a history rewrite, so the gate blocks the exact step
  its own rule book prescribes — and the gate's message says not to work around it. A guard
  that refuses the documented repair is how a guard earns its way into `--no-verify`, which
  is the failure mode the leakscan's own phone-number docstring already names.
- **fixed:** `tag` is gone from `PUBLISH_RX`; a tag reaches a remote only through a push
  (`--tags`, `<remote> <tag>`, `refs/tags/…`) and every one of those forms is caught by the
  `push` half — the narrowing removes a false block and opens no hole, which is the only
  shape of narrowing a safety gate may take.
- **fixed when:** `tests/unit/test_leakscan.py::…::test_a_local_tag_is_not_a_publication_
  either` (a `git tag` in the DIRTY repository passes — a clean one would pass for the wrong
  reason and stay green with `tag` still in the pattern) and
  `test_but_pushing_tags_to_a_remote_still_is` (three push forms still blocked). Both green,
  22 in the file; mutation-proven — putting `tag` back turns the first one red.

### B-68 — a review finding's `line` is rendered with an `L` prefix whatever it holds, so prose becomes a line number
- **state:** open
- **reported:** 2026-08-23 by this session, during the required visual check of
  `findings-path-resolvable` on the Learnings screen
- **measured:** dashboard, Learnings tab of a registered project, a HIGH finding rendered
  as `File: /home/.../tests/unit/target.test.ts L(file does not exist)`. The stored value
  is prose the reviewer put on the `LINE:` line, and `web/src/components/LearningsPanel.tsx`
  renders `L{issue.line}` unconditionally. `_parse_review_issues`
  (`lib/set_orch/verifier.py`) takes whatever follows `LINE:` verbatim, with no shape check.
- **why it matters, and which way it fails:** it reads as a location. `L(file does not
  exist)` is a claim about *where* the finding is, made out of a sentence about *whether the
  file exists at all* — and the reassuring direction, because a reader who scrolls past it
  sees a finding that looks located.
- **fixed when:** a `line` that is not a line reference is not rendered as one — either the
  parser rejects a non-numeric `LINE:` value at the point it is stored, or the row renders
  the prefix only for a numeric value. Held by a test that feeds `line: "(file does not
  exist)"` through the row and asserts the `L` prefix is absent.

### B-67 — the restore control runs on the first click, next to `+ start an agent`, and its count is the blast radius
- **state:** fixed in the surface (`<sha>` — this commit); the spec delta is still open
- **reported:** 2026-08-23 by the user, with a screenshot — *"és hiba túl közel van a
  restore gomb és krédezzen rá!!!!!"*
- **measured:** live, on this machine, twice in one hour:
  - the user mis-clicked the control and **21 agents started** on `consumer-app`
    (`journalctl --user -u set-web`: `10:44:02`–`10:44:24`, *"20 started, 15 skipped"*
    then *"1 started, 50 skipped"*), plus 3 on `set-core` at `10:43:51`. Nothing undid
    them except stopping each one by hand.
  - the screenshot shows why: `+ start an agent` and
    `⟳ Restore 21 of 53 — 2 already running, 30 cannot be resumed` sit in the SAME
    header row, a few pixels apart. One is additive and cheap; the other starts
    twenty-one processes that immediately begin reading context.
  - the same shape hit this session minutes earlier: an Enter keypress submitted the
    start form and started an agent nobody asked for.
- **fixed when:** the control asks before acting, naming the count and the project, and
  a first click sends NOTHING to the server. Held by
  `web/tests/unit/fleetRestoreSurface.test.tsx` — the assertion is the absence of a
  POST, not the presence of a dialog, because a confirmation that is drawn but not
  obeyed looks identical from the outside. Mutation-checked: reverting to the
  run-on-first-click behaviour fails 8 tests.
- **still open:** the `agent-fleet-restore` spec still describes a control that acts on
  a click, so this behaviour change needs its delta. Also unexamined: whether the same
  one-click exposure exists on `RestoreFromEmpty` and on the column indicator.

### B-66 — `set-list` presents a prunable worktree as a live one, and so does the Worktrees page
- **state:** open
- **reported:** 2026-08-23 by this session, while adding worktree selection to the fleet
  start form (`fleet-start-agent-in-worktree`).
- **measured:** in this repository, same moment:
  - `git worktree list --porcelain` returns **four** entries, and **three** carry
    `prunable gitdir file points to non-existent location` — their directories no
    longer exist.
  - `set-list` prints all four under "Worktrees for ..." with a `Path:` line each,
    with nothing distinguishing the three that are gone.
  - the dashboard's Worktrees page reads `_list_worktrees`, which parsed the
    `worktree`, `HEAD`, `branch` and `bare` lines and **dropped `prunable`** — so a
    vanished worktree parsed identically to a live one.
- **fixed when:** `set-list` marks or omits a prunable entry, and the Worktrees page
  shows it as prunable rather than as live. The parser half is already done
  (`_list_worktrees` now carries `prunable` and `is_main`, with
  `tests/unit/test_worktree_locations.py` holding it); what is open is the two
  surfaces that still render every entry the same way.
- **note:** the fleet start form and its guard already refuse prunable locations, so
  the *startable* path is covered. This entry is about the two surfaces that only
  DISPLAY — which is the false-value class: a value the system no longer stands
  behind, shown next to ones it does.

### B-60 — nothing can be copied out of a terminal: there is no clipboard path, and mouse tracking eats the selection
- **state:** open
- **reported:** 2026-08-22 by the user — *"copy-pase mintha nem mene a terminal
  ablakokban most"*.
- **measured:** live fleet screen, the `set-core-bugfix2` terminal, in the browser:
  - the xterm element's class list is `terminal xterm xterm-dom-renderer-owner-1
    **enable-mouse-events** focus` — the agent's TUI turned mouse tracking on, so a
    plain drag goes to the agent instead of selecting. After a plain drag
    `.xterm-selection` has 0 children and `window.getSelection()` is empty.
  - with **Shift** the selection does happen: after a shift+triple-click the helper
    textarea holds the line and reports `selectionStart=0 selectionEnd=90`, and the
    highlight is visible on screen. So selection is not broken — the ROUTE into and
    out of it is missing.
  - no clipboard addon is installed: `web/package.json` carries `@xterm/addon-fit`
    and `@xterm/addon-web-links` only.
  - `FleetTerminal.tsx` attaches no `attachCustomKeyEventHandler`, so Ctrl+C goes
    through the core — `evaluateKeyboardEvent` → `triggerDataEvent` →
    `preventDefault` — which means it **sends SIGINT and does not copy**. And every
    keystroke clears the selection anyway: in the bundle,
    `this._coreService.onUserInput((()=>{this.hasSelection&&this.clearSelection()}))`.
- ~~**the half that was never broken:** PASTE works and always did.~~ **WRONG, and
  corrected 2026-08-22 the same evening — see B-62.** That measurement delivered a
  synthetic `paste` event, which is a power the harness has and the reader does not.
  A real `Ctrl+V` never pastes: the core sends `\x16` to the pty and calls
  `preventDefault`, so the browser's own paste never starts. Measured with a page
  `keydown`+`paste` probe: `Ctrl+V` → `defaultPrevented: true`, **zero** paste
  events. The half declared safe was the half that was broken, and the wrong claim
  is kept here rather than erased because the DEFECT CLASS is the durable part:
  driving a thing with an API the user does not have measures a different system.
- **fixed when:** after a selection, one documented key (Ctrl+Shift+C) or the
  header's copy control puts the selected text on the clipboard with nothing
  reaching the pty, and the screen SAYS that selecting needs Shift while the agent
  has mouse tracking on.
- **shipped, and what is verified — `76f95def`, partial:** the copy control, the
  Ctrl+Shift+C key, the amber "the agent is reading the mouse" icon and the
  outcome notice are all on screen (LOOKED at, 1517 px), and the control reports
  honestly with nothing selected — `not copied: nothing is selected — hold Shift
  and drag over the text first`. What is **NOT** verified is the copy of a REAL
  selection: browser automation cannot make one. Measured — a synthetic
  shift+drag leaves `.xterm-selection` empty (`had:0` immediately after the drag),
  while a hand-drag paints a highlight. The harness has different powers than the
  hand here, so the last step needs a person: select with Shift held, press
  Ctrl+Shift+C, paste elsewhere. The entry stays open until somebody has.

### B-65 — the panel was doing the copy itself; the browser was going to do it
- **state:** open (B-65's own fix REFUTED in the real browser 2026-09-01 — round 4 in flight)
- **refuted, measured 2026-09-01:** the reader, in their own visible tab, on the served
  bundle that verifiably contains the B-65 code (`index-BeWfgT0_.js` carries the fix's
  strings; `set-web` restarted 09:13 that morning): **"I can't right click copy, or just
  select then Ctrl+C."** Both gestures of the fixed-when condition, failing together, is
  the finding: the design assumed the browser's own copy machinery would act on xterm's
  selection. It cannot — **xterm's selection is not a DOM selection** (B-60's own
  measurement: `window.getSelection()` empty), and the right-click mousedown clears the
  xterm selection before the context menu opens, so the menu's Copy item acts on nothing.
  The browser was never going to do this copy. Round 3's mechanism was derived from a
  hidden-tab measurement of `execCommand` returning `false` — a context the reader is
  never in — which is the same defect class the entry itself names: measuring a
  different system. Round 4 returns the copy to the panel, performed synchronously
  inside the user gesture (real keydown / contextmenu, transient activation intact —
  the context `execCommand` has always worked in), and makes right-click-with-selection
  a copy in its own right.
- **reported:** 2026-08-23 by the user, third round — *"beillesztés szöveg ment copy még nem"*,
  and then the observation that redirected the whole thing: *"semmi nem jelenik meg es ha eger
  jobb gomb akkor is eltunik a kijeloles de nem masolja"*.
- **why that one sentence is the finding:** the MOUSE fails the same way. Two rounds had been
  spent treating this as a keyboard problem — B-60 picked a key Chrome had already claimed,
  B-64 replaced the clipboard call with a synchronous one. A path that fails for the key AND
  for the right button is not about keys and not about which clipboard API is called. It is
  the panel performing work the browser was going to perform.
- **the cause, and it was in our own fix:** the handler cleared the selection SYNCHRONOUSLY,
  in the keydown, on the reasoning that copying should leave the interrupt one keystroke away.
  Correct about the goal, wrong about the mechanism — the browser copies the selection that
  exists when the event finishes, so clearing it in the handler destroys the very thing being
  copied. Both clipboard APIs were then the only remaining path, and both are refused or hang
  wherever the browser does not consider the document eligible.
- **the fix, and it is the same shape that made paste work:** decline the keystroke and get
  out of the way. Nothing is cleared in the handler. A `copy` listener answers the browser's
  request for the data with the terminal's selection, which is what PROVES a copy happened —
  the announcement hangs off that event rather than off our own call, and it covers the
  context menu as well as the key. The selection is cleared one macrotask later, so the
  interrupt is still one keystroke away. If the browser never asks within 400 ms, the
  clipboard APIs run as a fallback and announce whatever they answer, so **silence is
  structurally impossible** — which is the property that failed in all three rounds.
- **measured:** 7 new tests, 5 of 5 mutants caught (synchronous clear restored, the data not
  set, the fallback firing after a successful copy, the fallback removed entirely, a copy
  event taken while nothing is selected). 852 web tests green, `npx tsc -b` silent.
  One existing test had to CHANGE rather than pass — it demanded the synchronous clear — and
  the reason is recorded in it rather than edited away.
- **NOT verified in a browser, and it cannot be from this session:** the MCP-driven tab is
  structurally `visibilityState: hidden`, where Chrome refuses `execCommand('copy')` outright
  (measured: returned `false`) and stalls `writeText` (measured: 4.7 s, no answer). Whether a
  reader's own visible tab copies is exactly the thing this session cannot press a key in.
- **fixed when:** the reader selects with Shift, presses Ctrl+C, and PASTES THE TEXT SOMEWHERE
  ELSE. A "copied N chars" notice is a claim about the mechanism; three rounds of this entry
  exist because the mechanism was not the thing that was broken.

### B-64 — copying said NOTHING and cleared the selection: the async clipboard write never answers
- **state:** open
- **reported:** 2026-08-23 by the user, testing the B-63 fix — *"tudod mi nem megy? ha innen
  ctrl-c"*, and then the detail that locates it exactly: *"1 és eltűnik a kijelölés"* — no
  message in the header at all, and the selection gone.
- **measured:** those two observations together leave one candidate, and that is why the
  report was worth more than a stack trace. **The selection vanishing proves the handler
  RAN** — `term.clearSelection()` is only called on the copy branch. **The silence proves
  the write never answered** — every settled outcome, success or refusal, renders a notice.
  So the fault is in `navigator.clipboard.writeText`, not in the key handling.
  Corroborating, from this session: the same call did not return in **4.7 s** from a tab
  whose `visibilityState` was `hidden` (`clipboard-write: granted`, `hasFocus: true`), and
  the B-60 commit had already recorded a **45 s** non-return. That measurement alone could
  not have decided it — a hidden tab is a documented reason for Chrome to stall — which is
  why the reader's observation is the evidence and mine is only the corroboration.
- **why the existing 2 s race did not save it:** it turns a hang into a *reported* failure,
  which is the right thing and still leaves the reader unable to copy. A guard that converts
  silence into a message is not a repair for the thing that was silent.
- **the fix, and its shape:** the SYNCHRONOUS `document.execCommand('copy')` runs FIRST,
  inside the keystroke's own transient activation; the async API stays only as a fallback.
  Order is the whole fix — a fallback that runs second cannot rescue a call that never
  settles. Focus is restored to whatever held it, because a copy that moved the keyboard out
  of the terminal would be its own defect.
- **fixed when:** the reader selects with Shift, presses Ctrl+C, and PASTES THE TEXT
  SOMEWHERE ELSE. Nothing short of the paste proves it — a header saying "copied" is a claim
  about the mechanism, and this whole entry exists because the mechanism reported nothing
  while the result was also absent.

### B-63 — the shipped copy key cannot be pressed in Chrome: Ctrl+Shift+C is the browser's own DevTools shortcut
- **state:** open
- **reported:** 2026-08-23 by the user, testing the B-62 fix — *"beillesztes szoveg ment,
  copy terminalrol nem"* and, decisively, *"ctrl shift c pedig elohozza a debug windowt"*.
- **measured:** the reader's own observation is the measurement, and it is the one this
  session could not have made: `Ctrl+Shift+C` opens Chrome's DevTools element inspector.
  That shortcut is handled by the browser BEFORE the page sees the keystroke, so
  `attachCustomKeyEventHandler` — which is what B-60 relied on — never runs. The handler is
  correct; the key is unreachable.
- **what this says about B-60, and it is the durable half:** the copy path was verified by
  asserting that the DECISION function returns `true` for `Ctrl+Shift+C`, and by clicking the
  header's copy control. Both passed, and both were about the mechanism. Nothing in either
  check could see that the reader's finger never reaches the handler — the same class as
  driving a thing with an API the user does not have. **A keyboard shortcut is not verified
  until somebody presses it in the browser the reader uses.**
- **the paste half is CONFIRMED working** by the same round: *"beillesztes szoveg ment"*.
  B-62's text half is therefore verified by the reader, not only by this session.
- **the image half is absent as designed**, not regressed — see B-62 and the
  `terminal-image-paste` change.
- **fixed when:** the reader can copy a selection out of an agent terminal with a key Chrome
  does not claim, pressed in Chrome, with the copied text pasted somewhere else to prove it —
  and the interrupt is still reachable.

### B-62 — Ctrl+V does not paste into an agent terminal, and a clipboard IMAGE has no path at all
- **state:** open
- **reported:** 2026-08-22 by the user — *"ctrl-c és ctrl-v nem mukodik most agent
  terminalban. kepet sem tudo vagolaprol betenni. korabban mind mukodott"*. The
  "previously" is a native terminal emulator, not this panel: the panel has never
  had either path (see the correction on B-60).
- **measured:** live fleet screen, the `set-core-bugfix2` terminal, with a
  capture-phase `keydown` + `paste` probe installed on the document:

  | key | `keydown.defaultPrevented` | `paste` events |
  |---|---|---|
  | `Ctrl+V` | **true** | **0** |
  | `Ctrl+Shift+V` | false | 1 — `types: ["text/plain"]`, the text reaches the pty |

  The cause is in the emulator, not in this repo's code:
  `@xterm/xterm` 6.0.0, `lib/xterm.js` — `evaluateKeyboardEvent` maps a plain
  `Ctrl`+letter to `String.fromCharCode(keyCode-64)`, so `Ctrl+V` becomes `\x16`
  (SYN); `_keyDown` then runs `triggerDataEvent(key)` followed by
  `this.cancel(e,!0)` → `preventDefault()`. The browser's native paste is
  cancelled before it starts. `Ctrl+Shift+V` falls through with no `key`, so
  nothing is cancelled and xterm's own `paste` listener on the helper textarea
  does the work — which is why exactly one of the two works today.
- **the image half is a separate absence, not the same bug:** even the working
  `Ctrl+Shift+V` delivered `types: ["text/plain"]` only, and xterm's paste handler
  reads `clipboardData.getData("text/plain")` and nothing else. A clipboard image
  therefore cannot reach the pty by any key. The agent runs behind a pty on the
  server and has no access to the reader's browser clipboard, so this is a
  capability to be BUILT (accept `image/*` from the paste event, put the bytes
  where the agent can read them, type that path), not a regression to be undone.
  It is a new capability → OpenSpec, not a direct fix.
- **Ctrl+C is deliberate and stays deliberate:** it goes to the pty as SIGINT
  (B-60), copy is `Ctrl+Shift+C`. What the report shows is that the DECISION is
  invisible at the keyboard — the reader presses the key their other terminal
  uses and gets nothing they can see.
- **NOT measured, and it needs a human:** whether `Ctrl+Shift+C` actually reaches
  the clipboard for the reader. `navigator.clipboard.writeText` timed out at 3 s
  from this session — but the tab's `document.visibilityState` was `hidden`
  (`hasFocus: true`, `clipboard-write: granted`), which is a documented reason for
  Chrome to stall it. That is a fact about the measuring tab, not about the
  product, and it must not be written down as one.
- **fixed when:**
  1. `Ctrl+V` on a focused terminal fires exactly one `paste` event and the text
     appears in the agent's prompt — the same probe above going from
     `{defaultPrevented: true, paste: 0}` to `{defaultPrevented: false, paste: 1}`;
  2. and the header says which keys do what, so the Ctrl+C decision is legible
     where the reader is standing rather than only in this file.
- **shipped, and what is verified — `b4d7aa87`, PARTIAL:** the text half is done and
  measured end to end. The custom key handler now declines `Ctrl+V` and
  `Shift+Insert`, which is the whole repair, because xterm consults it before it
  cancels. On the same live terminal after the fix: `Ctrl+V` →
  `defaultPrevented: **false**`, **1** paste event, 17 chars, and the text appeared
  in the agent's prompt. Mutation-checked: removing the one line turns
  `fleetTerminalPasteKey.test.tsx` red, and the restore was grep-verified.
  **The entry stays OPEN for the image half** — that is a capability nobody has
  built, not a line to delete.

### B-61 — an agent tile's header eats 5-6 rows and leaves almost nothing for the content
- **state:** closed 2026-08-22 — LOOKED at on the same three agents (see *state after
  the fix* below: 38 px of header, 333 px of terminal). The entry stays here with its
  evidence; a deleted entry and one that was never written look the same.
- **reported:** 2026-08-22 by the user, with a screenshot — *"a consumer-app 3
  agentjénél alig marad hely a terminal tartalmának mert tul sok helyet elvisz
  felette a heder … sztem 2 sor kellene egy layout/agent fejlécnek összesen"*.
- **measured:** three agent tiles in the screenshot, each carrying above its
  terminal: a title + icon row, a `says:` block of 2-3 lines, an `N file(s):` line,
  an **always-open** `send an instruction …` input row, and then a separate
  `terminal live ✂ >` row — 5-6 rows before the content, while the terminal itself
  gets about 10.
- **fixed when:** the tile header is at most 2 rows; the instruction box is CLOSED
  by default and opens on a control; the agent's own icons sit in the layout icon
  row rather than on a line of their own. Evidence: LOOKING at the same three
  agents, plus the header's measured height in rows.
- **state after the fix:** closed for the header itself — LOOKED at on the SAME
  three agents, 1517 px, two columns. The tile header is now **22 px of title row
  + 16 px of `says:` row = 38 px**, the instruction row measures **0**, and the
  terminal gets **333 px** on every one of the three. What made the rows:
  - the instruction box opens from a control in the title bar. Where an agent
    cannot be instructed at all there is no control and its one-line reason still
    stands where the box would be — otherwise the seat's absence would go unsaid
    and `↳ ?` elsewhere on the tile would be the only trace of it;
  - the focus takes ONE line with the whole sentence in its tooltip, and the file
    NAMES fold into a count on the same row (names in the tooltip). Enlarged, the
    names come back.
- **what was tried and REVERSED, because it crossed from compacting into
  hiding:** standing the whole `says:` block down while the terminal or the log is
  open. It reads well, and it is wrong: the declared focus comes from the
  messaging bus, the log does not carry it, so that row is the only place the fact
  exists. A unit test caught it, not the screen.
- **the icon question, asked and answered:** *"agent ikonjai miért nem épülnek be
  a layout ikonjai alá közvetlen"* was ambiguous, so it was put to the user with
  the two readings drawn out rather than guessed at. The answer — *"igen, egy
  sorba kerüljön a csempe ikonja és a layout ikon"*, resolved to: **the
  terminal's status row moves into the tile's title bar.** The tile had two icon
  rows for one agent, one directly under the other.
  - done with a **portal**, not by lifting state: phase, the attach
    acknowledgement and the copy outcome live in the terminal, and handing them
    to the tile would put a second copy of each somewhere that can disagree with
    the socket. Absent a slot the row still renders in place — a component that
    only draws its header when someone remembers to pass a slot would one day
    render headerless and say nothing.
  - **a defect the LOOKING found, and only the looking:** with the status row
    beside it the title bar's left half ran out of room and dropped `4m ·
    2657090` onto a line of its own — a merge made to save a row gave the row
    back, on exactly the narrow tiles it was meant to help. Fixed by letting that
    half truncate instead of wrap while a terminal shares the line.
  - **measured after, same three agents, three columns, 1517 px:** head 22 px +
    `says:` 16 px = **38 px**, a terminal row of its own measures **0**, and the
    terminal itself is **376 px** (333 before the merge). The cost, stated: the
    name and the branch truncate on a narrow tile — `consumer-app-atne…`, `quiet d…`
    — with the full text in the tooltip.
  - the portal is held by a test that fails without it (measured: removing
    `createPortal` turns it red; the restore was grep-verified).

### B-59 — in a three-column grid the terminal wraps to a few characters per line and stops being readable
- **state:** open
- **reported:** 2026-08-22 by this session, while looking at the fleet screen to
  confirm a rename — not what was being checked, which is why it is worth writing
  down rather than remembering.
- **measured:** LOOKED at, 1568 px viewport, three-column layout. Two tiles render
  their terminal one WORD per line: `gy / ulón / opsx:ff / hange, / s / zólj, / ogy
  / zt / egyem-e`. The prompt line beneath it is legible, so the pane is alive and
  relaying — it is the width that is wrong. A terminal is a fixed-grid device that
  assumes ~80 columns, which is roughly 560 px at this font; a third of 1568 px
  minus the chrome is well under half of that.
- **the shape, which this repo has already paid for once:** the same finding is
  recorded in `fleetDocks.defaultDockSize` — 320 px "was not a smaller terminal, it
  was a broken one". The docked case was fixed by measuring; the GRID case was not,
  so the defect came back through the other door. A per-axis default fixed one
  caller rather than the rule.
- **not caused by the rename work**, and it does not block it: the names, the
  pencil and the state lines all render correctly in the same screenshot.
- **fixed when:** a terminal pane never renders below the width its own emulator
  needs — either the column count refuses to squeeze a tile that holds an open
  terminal, or the terminal says it cannot be shown at this width instead of
  showing a column of syllables. The check is the screenshot: open a terminal in
  the three-column layout and read a line of it.

### B-58 — the durable stores fsync the FILE and not its directory, so a write can vanish in a reboot
- **state:** open
- **reported:** 2026-08-22 by this session, after a hand-made arrangement disappeared.
- **measured:** at 09:52 today `~/.local/share/set-core/fleet-layout.json` contained
  `docks: {"set-core": [{"kind": "agent", "id": "set-core-bugfix", "edge": "right"}]}`
  — read and quoted at the time. It now contains `docks: {}` and its mtime is
  **2026-08-21 23:30:12**, i.e. older than the reading. `last -x reboot` shows two
  further boots today at 10:52 and 10:53. So the version that carried the dock was
  written after 23:30 and is gone, along with its mtime — the shape of a lost
  rename rather than of an overwrite.
- **the mechanism, and it is in both stores:** `layout._write_atomically` and
  `roster._write_atomically` write a temp file, `fsync` the FILE, then `os.replace`.
  The rename itself is a directory operation, and the directory is never fsynced
  (`grep -n "fsync\|os.replace" lib/set_orch/fleet/{layout,roster}.py` → four lines,
  no `O_DIRECTORY` open anywhere). `os.replace` is atomic with respect to readers;
  it is NOT durable across an unclean shutdown until the parent directory's entry
  is flushed.
- **why it matters more than it looks:** these two files exist precisely to survive a
  reboot. The roster is what a restore reads, and it now carries the names a person
  put back by hand — the thing this whole change was for. A write that is atomic but
  not durable is the reassuring kind of wrong: every check passes, the file is
  complete and parsable, and the loss is invisible until someone remembers what was
  there.
- **fixed when:** both writers open the parent directory and `fsync` it after the
  replace. The check: write, then `debugfs`-free but sufficient — kill the machine
  with `echo b > /proc/sysrq-trigger` on a scratch copy of the flow, or at minimum a
  unit test asserting the directory fd is fsynced (the mutation: remove the dir
  fsync and the test fails).

### B-56 — restore reports `started` for a session that has not resumed: it is sitting on a dialog nobody can see
- **state:** open
- **reported:** 2026-08-22 by the user, on two separate fleets — *"van ami
  visszajött de nem terminálban"* and *"consumer-app 6 agentje most állítottam
  vissza, ott egyiket sem tudom szerkeszteni"*.
- **measured:** LOOKED at, 2026-08-22. After a restore, `POST /api/fleet/roster/
  set-core/restore` answered `started: 7`, all `name_source: "restored"`, and
  `GET /api/fleet/agents` reported all 9 `population: "started-here"` with a
  terminal label — so by every check the framework performs, the fleet is back.
  Opening the terminal on `set-core-bb` shows what the process is actually
  doing: *"Resuming the full session will consume a substantial portion of the
  context limits. We recommend resuming from a summary. → 1. Resume from summary
  (recommended). Enter to confirm · Esc to cancel."* The conversation has NOT
  resumed; the process is blocked on a keystroke. Same on `set-core-e2`, and
  `bb`, `4f`, `33` all carry `dialog open` in their state line.
- **and what the tile shows instead:** with the terminal pane closed — which is
  how every tile comes back, because which panes are open is remembered per
  browser and keyed on the label — the tile renders the transcript and the
  sentence *"no input: this session has no seat on the messaging bus"* (B-48).
  So the one place that could take the keystroke is the one thing not on screen,
  and the sentence that IS on screen says, in effect, you cannot write here.
- **why it is not merely B-48 again:** the framework's own report is wrong in the
  reassuring direction. `started` is true of the PROCESS and false of the
  session, which is the mechanism-versus-result split: the check asks "did an
  agent start", the reader asks "is my conversation back". A restore of nine
  that leaves four blocked on an unanswered dialog reads as a complete restore.
- **measured constraint on the fix:** there is no flag that skips it —
  `claude --help` offers `--resume`, `--continue`, `--fork-session`, and nothing
  that pre-answers the summary prompt. And it should not be pre-answered blindly:
  summary-versus-full is a decision about the user's own context, and choosing it
  for them silently discards conversation they may want.
- **fixed when:** a restored agent whose terminal is waiting on a dialog is
  visible AS THAT on the tile — a state the reader can act on, with the terminal
  one click away — and the restore result stops calling such an entry plainly
  `started`. The check: restore a large session, and without opening any panel,
  the screen says it needs an answer.

### B-57 — a runtime roster was committed, and it carries consumer project names and home paths into a PUBLIC repo
- **state:** open — the file is out of the working tree and gitignored (this
  commit), but **it is still in local history** and must be scrubbed before the
  next push.
- **reported:** 2026-08-22 by this session, while writing a handoff — noticed
  because the same mistake was about to be repeated with a second snapshot.
- **measured:** `openspec/changes/archive/2026-08-21-fleet-agent-restore/.roster-before-reboot.json`
  was added in `a7e5b5de` and re-touched by `7a6330a9`. Its `projects` keys are
  five consumer project names plus `/home/tg`, and 15 lines carry absolute home
  paths. `set-leakscan` classifies it `home-path (15) [BLOCKS]` and refuses the
  push, and `git branch -r --contains a7e5b5de` returns EMPTY — so nothing is
  published and the gate is doing its job. That is the only reason this is a
  defect and not an incident.
- **why it happened, which is the reusable half:** the artifact was deliberate
  and its intent was right — a snapshot of the roster taken before the reboot,
  as evidence. What was wrong is that the evidence was RAW RUNTIME DATA. The
  rule this repo already states is that set-core may read a consumer's data and
  must persist nothing derived from it; an evidence file is persistence, and it
  is the shape that feels exempt because it is "just a measurement".
- **fixed when:** `set-leakscan --tree` is clean, and `git log --all -- '*roster-before-reboot.json'`
  returns nothing. The scrub is a history rewrite (`git filter-branch --index-filter`)
  over the 95 unpushed commits — cheap while unpushed, and deliberately NOT done
  in the same breath as this entry: two other sessions are committing in this
  tree right now, and rewriting refs under them is how their work disappears.

### B-55 — eleven commit SHAs cited in the rule book and this register do not exist
- **state:** open
- **reported:** 2026-08-22 by this session, while closing B-49..B-54 — the SHA it had just
  written was checked before being believed, and that check found the others.
- **measured:** every backtick-quoted short SHA in `openspec/bugs/README.md` was resolved
  with `git cat-file -e`. Eleven fail: `038c39e3`, `0b211f2f`, `28ef5ce7`, `387ba8c2`,
  `a2006254`, `ae9706bb`, `bf33e28e`, `c4f4842f`, `e2eb3dab`, `e52ccdc4`, `f64c7554`.
  `ae9706bb` is also cited in `CLAUDE.md`'s shipped-safety-track list. The commit it names
  exists — `git log --all` finds *"separate scaffold from knowledge with `once: true`"*
  dated 2026-07-24 — but under **two** different SHAs (`8e853fba`, `67bdabf2`), neither of
  them the cited one. Same subject, same timestamp, different hash: history was rewritten
  at least once before today and the references were never updated.
- **fixed when:** every SHA cited in the register and in CLAUDE.md resolves. Better: a check
  that fails when one does not, because this class is invisible — a dead SHA reads exactly
  like a live one until somebody types it.
- **⚠ what this session cannot rule out.** While repairing its own leak (a commit message
  carrying three consumer names, rewritten before anything was pushed), this session ran
  `git reflog expire --expire-unreachable=now --all` and `git gc --prune=now --aggressive`.
  That destroys unreachable objects. The duplicate-SHA evidence above says these references
  were stale well before today — but if any of the eleven were unreachable-yet-still-in-the-
  reflog this morning, that gc removed the last handle to them, and **there is now no way to
  measure which**. Recorded as an unknown rather than argued away: the honest state is that
  the references are dead, the cause is probably an older rewrite, and the proof is gone.

### B-53 — the frustration detector inverts delight into anger, and the false label is then injected into later sessions
- **state:** closed (`259ab007` stopped the injection the same hour it was reported; `9f02e096` removed the detector)
- **reported:** 2026-08-21 by the user — *"feltételezem, hogy lehet ártott is valahol"* — and measured the same hour.
- **measured:** `set-memory recall "frustrated" --tags frustration` returns, verbatim:

  ```
  ⚠️ User frustrated (moderate): szuper!!! akkor inditsunk egy futast? ...
  ⚠️ User frustrated (moderate): pont igy akartam!!! akkor viszont ne reseteljunk ...
  ```

  Both are the user being **pleased**. The detector fires on exclamation marks, so
  enthusiasm is stored as anger (`_save_frustration_memory`,
  `lib/set_hooks/events.py:149,502`). It does not stop at storage: over 21 days of
  transcripts (4958 files under `~/.claude/projects`), 187 memory lines were injected
  into sessions and **168 of them (89.8 %) were these frustration records**. Their
  payloads are not knowledge at all — they are raw `<task-notification>` blocks,
  `<cross-session-message>` bodies, agent system prompts, and meeting-transcript
  fragments captured verbatim from whatever prompt was in flight.
  Exactly **one** line in 187 was a reusable project fact.
- **fixed when:** no memory is written with a sentiment label the prompt does not
  support, and no injected memory's body is a harness artifact. Note the harm
  direction: injecting `⚠️ User frustrated` into a fresh, unrelated session tells the
  model the user is angry when they were delighted, and hands it an out-of-context
  instruction as if it were remembered truth. This is worse than an empty injection.
- **also:** the same path persists meeting-transcript content — personal names,
  spoken business detail — into the memory store. That is the carrier
  [External Project Confidentiality](../../CLAUDE.md) names explicitly
  ("session-end extraction saves insights automatically"), and it is not hypothetical
  any more.

### B-54 — the useful citations all trace to the NATIVE file memory, none to shodh
- **state:** closed (the decision it supports is taken and recorded: openspec/changes/remove-shodh-memory, shipped) (evidence entry — it decides B-49..B-53's disposition)
- **reported:** 2026-08-21 by this session, after the user asked whether any read-back
  had ever been useful.
- **measured:** in one project's transcripts the agent cited remembered facts and acted
  on them — a named alert channel, a *fetch-before-allocating-an-id* rule, a pending
  deploy item. Each traces to a hand-written file in that project's native memory
  directory (`project_alerts-channel.md`, `feedback_bug-id-fetch-before-allocate.md`,
  `project_mcp-prod-deploy-pending.md`). Grepping the same three facts across the
  **120 shodh injection blocks** in that project's transcripts returns `0`, `0`, `0`.
  So the two systems ran side by side on the same project, and only one of them
  delivered anything a session used.
- **fixed when:** not a code fix — this entry closes when the decision it supports is
  taken and recorded: the native file memory becomes the framework's memory layer, and
  the shodh hooks stop writing.
- **caution on the method:** the first sweep of this measurement counted `From memory:`
  and reported 13 files. That string is in `CLAUDE.md`, hence in every transcript — the
  measurement was inside the corpus it measured. `rg` also reported `0` for a pattern
  `grep -a` found, because it treats these transcripts as binary. Both wrong answers
  came back clean and confident.

### B-49 — the ONLY memory-injection path in the default hook mode returns nothing, for every query
- **state:** closed (`259ab007` unbound the hooks; `9f02e096`+ removed the code — the proactive path no longer exists)
- **reported:** 2026-08-21 by this session, while auditing whether shodh-memory still earns its place.
- **measured:** `HOOK_MODE` defaults to `lite` (`lib/set_hooks/util.py:157`), and in
  `lite` every PostToolUse/Subagent handler bails at `if HOOK_MODE != "full"`
  (`lib/set_hooks/events.py:210,265,296,318`). That leaves `handle_user_prompt`
  (`events.py:118`) as the one path that can inject, and it feeds
  `proactive_context(query, limit=3)`. Measured on five unrelated queries:

  ```
  proactive=0 recall=3  <- 'fleet rename'
  proactive=0 recall=3  <- 'worktree merge gates'
  proactive=0 recall=3  <- 'e2e playwright gate'
  proactive=0 recall=3  <- 'consumer integration contract'
  proactive=0 recall=3  <- 'memory hook'
  ```

  `set-memory recall` returns relevant hits on the same store and the same words;
  `set-memory proactive` returns `count: 0` with `semantic_threshold: 0.45`. So the
  store is fine and the retrieval used for injection is not. The system's own meter
  agrees — `set-memory metrics` over 7 days: **empty injections 98.6 % (3718 of 3769)**,
  usage rate 0.0 %, 2 explicit citations, 8465 tokens injected across 328 sessions.
- **fixed when:** `set-memory proactive "<any query that recall answers>"` returns a
  non-zero count, and `set-memory metrics` shows the empty-injection rate falling below
  the recall path's. Note the fail direction: an empty injection is indistinguishable
  from "no relevant memory", so nothing has ever reported this.

### B-50 — `set-memory export` prints a valid EMPTY export and exits 0 when it fails
- **state:** closed (`9f02e096` — export is gone with the CLI; the defect was proven in both directions first: with the daemon stopped the same command returned 7885 records where it had returned 0)
- **reported:** 2026-08-21 by this session.
- **measured:** `set-memory export --output <f>` on a store whose own stats say
  `total_memories: 7864` produced
  `{"version":1,"format":"set-memory-export","count":0,"records":[]}`.
  The cause is the fallback on `lib/memory/core.sh:810` —
  `) || { echo '{...count:0,"records":[]}'; return 0; }` — which converts any failure
  into a well-formed empty backup. The failure itself is in
  `~/.local/share/set-core/memory/set-core/set-memory.log`:
  `RuntimeError: Failed to create memory system: Failed to open storage at ".../set-core"`,
  i.e. the export path opens RocksDB directly and loses the single-writer lock to the
  running daemon, so it can never succeed while the daemon is up.
- **fixed when:** export goes through the daemon like `list`/`recall` do, a failure exits
  non-zero instead of printing an empty document, and
  `set-memory export | jq .count` equals `set-memory stats | jq .total_memories`.
  This is the reassuring-empty class: the backup path cannot fail loudly, so a
  zero-record backup has looked like a successful one for an unknown length of time.

### B-51 — `set-memory list --limit N` silently returns `[]` for N ≥ 58
- **state:** closed (`9f02e096` — list is gone with the CLI)
- **reported:** 2026-08-21 by this session.
- **measured:** bisected on the live store —
  `limit=56 -> 56`, `limit=57 -> 57`, `limit=58 -> 0`, `limit=59 -> 0`,
  `limit=100 -> 0`, `limit=8000 -> 0`. Output at 57 is 135 839 bytes and at 56 is
  131 738, so the boundary tracks response SIZE, not count. Exit status is 0 and the
  body is a well-formed `[]`.
- **fixed when:** `set-memory list --limit 8000 | jq length` returns the store's real
  count. Consequence while open: the store cannot be enumerated or audited at all
  beyond 57 records, and the GUI browse dialog reads the same call.

### B-52 — the knowledge graph has been empty through 56 → 7864 memories, so two documented recall modes are placebo
- **state:** closed (`9f02e096` — the graph is gone with the store)
- **reported:** 2026-08-21 by this session; first recorded 2026-02-16 in
  `docs/research/shodh-memory-audit.md` and unchanged since.
- **measured:** `set-memory graph-stats` today →
  `{"node_count": 0, "edge_count": 0, "avg_strength": 0.0, "potentiated_count": 0}`,
  with `set-memory stats` → `total_memories: 7864`. The February audit measured the
  same zeros at 56 memories, so 7808 further writes produced no node and no edge.
  `entities: []` on every record sampled (57 of 57), which is why: NER never runs on
  the CLI write path. Consequence: `--mode causal` and `--mode associative`, which the
  explore and apply skills pass, cannot differ from `--mode semantic` — the audit
  measured all five modes returning identical ids in identical order.
- **fixed when:** `graph-stats` reports a non-zero `node_count` after a `remember`, and
  the five modes stop returning identical result sets for the same query. Until then
  the honest repair is to stop passing the two modes rather than to keep documenting
  them.

### B-48 — a tile whose pty THIS framework holds says "no input", because the only way in it offers is the messaging bus
- **state:** open
- **reported:** 2026-08-21 by the user, after the restore — *"nem tudok a
  sessionökbe írni, mintha nem én nyitottam volna őket set- alól, hanem külső
  agent"*.
- **measured:** LOOKED at, 2026-08-21, tile `set-core-bb`: the header says
  `set-core-bb · waiting for an answer`, and where the input belongs it reads
  *"no input: this session has no seat on the messaging bus"*
  (`web/src/components/FleetInstruct.tsx:200`, reached when `instructable:false`
  and the terminal pane is closed). Yet `GET /api/fleet/agents` reports that same
  agent `population: "started-here", terminal_label: "set-core-bb"` — the
  framework holds its pty. Writing into it works: typed a character into
  `set-core-34`'s terminal from the browser and it arrived at the prompt. So the
  sentence is true about the bus and reads as a statement about the agent.
  6 of the 8 restored sessions have no seat (`sac agents --json` → only
  `set-core#039178b5` and `set-core#115270d4`, both re-enrolled at the restore
  minute), which is why it is the common case rather than an edge one.
- **fixed when:** a tile with a `terminal_label` never renders "no input". It
  names the way in that exists — open the terminal — and, per CLAUDE.md, offers
  ENROLMENT for the bus rather than staying silent about it. A tile with neither
  a seat nor a terminal keeps today's sentence.

### B-45 — the roster records the runtime's DERIVED name, so restore gives back the process and loses the name the user chose
- **state:** closed (`ad08ed86`, change `fleet-agent-identity`). Verified on the
  live record after the service picked up the code: every set-core entry in
  `~/.local/share/set-core/fleet-roster.json` now carries the framework's label
  (`set-core-34`, `set-core-bb`, …) and none carries a runtime-derived name.
  An agent the framework does not hold is recorded with `label: null` rather
  than with the derived name.
- **reported:** 2026-08-21 by the user, after the first real reboot — *"a nevek nem álltak vissza"*.
- **measured:** the owner's log before the reboot names hand-chosen labels —
  `journalctl --user -u set-agent-owner` → `a viewer attached to set-core-bugfix`,
  `set-core-restart`, `consumer-app-tools`. After restore the same log names
  `started set-core-34 … resumed session 039178b5…`. The roster entry for that
  session carries `label: set-core-c6`, which is the runtime's own
  `nameSource: "derived"` name from `~/.claude/sessions/<pid>.json`, not the
  owner's terminal label: `roster._entry_from` (`lib/set_orch/fleet/roster.py:112`)
  reads `agent.name`, and `discovery` fills `name` from `record.get("name")`
  (`lib/set_orch/fleet/discovery.py:311`). The chosen label exists only in
  `OwnerClient().list_agents()[].label`, which the roster never asks.
- **fixed when:** with an agent started under a hand-typed label, the roster entry
  for its session carries THAT label, and after a restore the tab strip shows it.
  Direction that must not be taken: a label the owner does not hold must not be
  invented — an entry whose label is unknown states so rather than filling in a
  derived name.

### B-46 — the displayed name and the terminal label diverge after a resume, and the screen shows one while the framework holds the other
- **state:** closed (`ec614fcb`, change `fleet-agent-identity`). Measured on the
  live endpoint afterwards: every held agent's `name` equals its
  `terminal_label`, the runtime's string moved to `runtime_name`, and the one
  live collision (pid 54272 named `set-core-33` while pid 43704 holds that
  label) no longer reaches the screen — 54272 is now shown as `set-core-2225`,
  its own label. A foreign agent whose runtime name collides with a held label
  is shown with its pid rather than under the other agent's name.
- **reported:** 2026-08-21 by the user, same report as B-45.
- **measured:** `GET /api/fleet/agents` right after the restore —
  `pid=43271 name=set-core-c6 terminal_label=set-core-34`, and seven more like it.
  A resumed session keeps its session id and gets a NEW derived name from the
  runtime, so the roster (which stores `name`) and the owner (which holds `label`)
  answer differently about the same agent from the moment of the resume. Already
  visible as a collision: pid 54272 is *named* `set-core-33` while pid 43704's
  *terminal label* is `set-core-33`.
- **fixed when:** one identity is displayed and it is the one every control keys
  on. `GET /api/fleet/agents` shows no agent whose displayed name is another
  agent's `terminal_label`.

### B-47 — a docked panel survives a reboot by LABEL, and restore recreates no label, so the pane comes back empty
- **state:** open — the mechanism is shipped (`b29e5240`: a rename carries the
  dock AND its stored width; `753021a7`: restore brings an agent back under its
  recorded label), and the unit tests cover both. It stays OPEN because the
  LIVE half is unproven: the owner service still runs pre-rename code, so no
  rename has yet completed on the running fleet, and the existing dock still
  names `set-core-bugfix` — a label lost before any of this existed. It closes
  when a docked agent has been renamed on screen and the panel followed.
- **reported:** 2026-08-21 by the user — *"a jobb oldali agent sem állt be jobb
  oldalra layout szerint (gondolom a neve miatt)"*. Their guess is correct.
- **measured:** `~/.local/share/set-core/fleet-layout.json` →
  `docks: {"set-core": [{"kind":"agent","id":"set-core-bugfix","edge":"right"}]}`,
  while no live agent carries that label (`GET /api/fleet/agents` lists
  `set-core-34/-bb/-e2/-42/-4f/-5c/-33/-2225`). LOOKED at, 2026-08-21: the right
  pane reads *"no running agent with this terminal in set-core — the panel is
  kept, not closed"*. The dock is keyed on `terminal_label`
  (`web/src/pages/Fleet.tsx:1880`), which B-45 does not restore.
- **fixed when:** after a restore of an agent that was docked before, its panel is
  on the same edge. The empty-pane message stays correct for a genuinely absent
  agent — it is the honest half of this, and must not be removed to hide B-45.

### B-35 — the "waiting for a human" count reads its OWN documentation as an open question, on a task that is already done
- **state:** closed (`70fd5577`)
- **reported:** 2026-08-20 by the user, from the screen — *"3 waiting for a human
  felül de ha rákattintok nem ugrik rá az elsőre, vagy ráugrik de az már nem abban
  a státuszban kellene legyen"*.
- **measured:** `GET /api/fleet/agents` →
  `set-core.awaiting = {"decision": ["fleet-view#9.15"], ..., "total": 1}`.
  The source line is `openspec/changes/fleet-view/tasks.md:148`, and it is
  `- [x] 9.15 …` — a task marked DONE, whose text *describes the mechanism*:
  «`connector.mark_awaiting` writes `<!-- awaiting: … -->` into the change's own
  task file». `open_decisions` (`lib/set_orch/fleet/awaiting.py:230`) matches
  `_AWAITING_MARKER` anywhere on the line, so the quoted example is read as a
  live marker.
- **two defects, and the second is the general one:**
  1. **A completed task cannot be awaiting a human.** The checkbox state is not
     read at all — `[x]`, `[ ]` and `[~]` are treated identically.
  2. **A marker quoted inside inline code is read as a marker.** The
     prose-read-as-fact class: the file documenting the mechanism is inside the
     corpus the mechanism scans.
- **the direction:** it INVENTS work. The header sends the reader to a project
  that is not waiting for anything, which is the fastest way to make a
  legitimate signal ignored — and the count is the first number on the screen.
- **fixed when / verified:** `open_decisions` over this repo returns `[]` while a
  fixture with a genuinely open `- [ ] 1.1 … <!-- awaiting: q -->` still returns
  it. Measured after: `GET /api/fleet/agents` → `awaiting: 2`, both consumer-app's
  (`orphaned: ["returns-and-commissions", "driver-photos-storage"]`), and the
  header on screen reads `2 waiting for a human`.
- **the guard:** a test asserts against THIS repository's own
  `openspec/changes`, because the fixture is written by whoever already
  understands the bug — and it was proven able to fire (both strippers removed →
  it fails).

### B-1 — an agent can only be stopped through an open terminal, and closing that terminal is a detach
- **state:** open
- **reported:** 2026-08-19 by the user (*"hogyan tudlak bezárni? nincs is ilyen
  gomb?"*), relayed by a peer session
- **measured:** the route exists (`lib/set_orch/api/fleet.py:586`) and the web UI
  calls it from exactly one place — `web/src/components/FleetTerminal.tsx:200`,
  the terminal header. So stopping is reachable only for an agent that has a
  terminal AND has it open. There is no stop on the tile.
  ⚠ The peer reported this as "the screen cannot stop an agent at all"; that is
  wider than what the code says, and the narrower statement is the one to work
  from.
- **the part that is worse than a missing button:** closing the terminal panel is
  a *detach*, stated in that component's own comment against requirement 5.4 —
  the owner keeps the pty. A reader who closes it can reasonably believe they
  stopped the agent. That is a false absence in a control: the screen suggests it
  is over while the process runs.
- **fixed when:** a stop is reachable from the tile without opening a terminal,
  one agent at a time, and the confirmation names what it stops — the label and
  the pid are different things and the reader sees the label.

### B-2 — nothing typechecks `web/tests/e2e/**`
- **state:** open
- **reported:** 2026-08-19 by this session, while checking a new spec
- **measured:** the root `web/tsconfig.json` is `{"files": [], "references": [...]}`,
  so `npx tsc --noEmit -p .` checks **zero files** and exits 0 on anything.
  `npx tsc -b` builds the referenced projects, and their includes are
  `tsconfig.app.json` → `["src"]` and `tsconfig.node.json` → `["vite.config.ts"]`.
  `npx tsc -b --listFiles | grep -c tests/e2e` → **0**.
- **why it survived:** Playwright transpiles without typechecking, so a type error
  in a spec shows up as a runtime failure or not at all. And `tsc --noEmit -p .`
  *looks* like a check — it is the command a reader reaches for, and it is the one
  that measures nothing.
- **fixed when:** a tsconfig covers `tests/`, and a deliberate type error in a spec
  makes the check fail.

### B-3 — the first row of the modules panel refuses: `core-rules` is a capability with no installable module
- **state:** open
- **reported:** 2026-08-19 by a peer session and independently measured here
- **measured:** the capability report for a project lists `core-rules`, `starter`,
  `capacitor-nextjs`, `nextjs`; `POST /api/fleet/projects/<name>/install` with
  `{"module":"core-rules","dry_run":true}` → **409** `no module named 'core-rules'
  ships with this framework (looked under .../modules)`. The other three → 200.
  So the capability namespace and the installable-module namespace overlap in 3 of 4.
- **why it matters more than a 409:** it is the first row in the panel, so it is
  the first thing a reader clicks. The surface renders it correctly as a refusal —
  the defect is upstream, in the two namespaces disagreeing.
- **fixed when:** every capability the report names either resolves to a module or
  is not offered as installable, and the panel's first row is not a dead end.
- **traced 2026-08-19, and it needs a DECISION rather than a patch.** The two
  namespaces are built from two different sources and neither is wrong:
  `framework_capabilities()` (`lib/set_orch/fleet/capabilities.py:186`) derives
  `core-rules` from the directory that ships the rules, `templates/core/rules/*.md`;
  `resolve_module()` (`lib/set_orch/module_install.py:447`) resolves a name by
  globbing `modules/*/*/templates/<name>/manifest.yaml`, and the core rules have
  no manifest and do not live under `modules/`. So the report is right that the
  capability exists and the installer is right that no module carries it.
- **two ways out, and the difference is who owns the files:**
  - **(a) make it installable** — widen the resolver to build a declaration from
    the same directory the report reads. Truthful, because those rules ARE
    deployed; `set-project init` does it. ⚠ But `templates/core/rules/*.md`
    deploy **un-prefixed into the project's own namespace** and are `once: true`
    seeded (see `ae9706bb`), so this panel would gain a button that writes files
    a consumer owns. That is a write path into a foreign tree, and this repo's
    whole 2026-07-19 safety track is about not adding one by accident.
  - **(b) make the report honest** — the capability declares that this panel
    cannot install it and names what does (`set-project init`). Not a false
    absence: the claim is *this surface cannot install it*, not *these rules do
    not exist*. Cheap, and it ends the dead end.
- **recommendation: (b), and (a) only on the user's say-so.** (b) removes the
  reported defect — the first row stops refusing — without this screen growing a
  new way to write into somebody else's repository. Left undone deliberately
  rather than half-built.

### B-4 — `check_requirements` cannot fire: no shipped module declares `requires:`
- **state:** open
- **reported:** 2026-08-19 by this session, while writing the 9.17 e2e
- **measured:** `grep -ln requires modules/*/*/templates/*/manifest.yaml` → no
  matches, across all three shipped manifests (`starter`, `capacitor-nextjs`,
  `nextjs`). The check itself is wired (`lib/set_orch/module_install.py:380`) and
  raises `InstallRefused`.
- **consequence:** the "refused for a missing requirement" path is code nothing can
  trigger, and its e2e assertion has to fulfil the answer rather than provoke it.
- **fixed when:** at least one shipped module declares a real requirement, so the
  refusal can be reached by clicking — `capacitor-nextjs` requiring `nextjs` is the
  obvious candidate and should be checked against what that module actually needs.

### B-5 — an agent becomes un-instructable because a *different* tile was enlarged
- **state:** closed (`0b211f2f`) — it was the remainder of task 7.3
- **fixed:** the row is a `div` with the same guarded click the card uses, and it
  carries `FleetInstruct` in a `compact` frame. Two regression tests, both
  mutation-proven: dropping the input fails one, dropping the guard fails the
  other — and the guard is the load-bearing half, because without it every click
  inside the input would also enlarge the row.
- **reported:** 2026-08-19 by a peer session at handover, verified here
- **measured:** with one tile enlarged the others render through `AgentRow`, and
  `AgentRow` carries neither the input nor the excerpt —
  `grep -c 'FleetInstruct|Excerpt'` over its body → **0**.
- **fixed when:** a row keeps its input, so enlarging one tile does not remove the
  ability to instruct the rest.

### B-6 — 14 changes fail `openspec validate --strict`
- **state:** open, long-standing, not this thread's
- **reported:** carried forward from the handoff profile (12 on 2026-08-17)
- **measured:** 2026-08-19 15:40 —
  `for c in $(ls openspec/changes/ | grep -v archive); do openspec validate "$c" --strict >/dev/null 2>&1 || echo "$c"; done | wc -l` → **14**
- **fixed when:** the count is 0, or each remaining one is named here with a reason.

### B-9 — the shipped statusline's `Agents: N` is always 0: it reads a key the runtime does not send
- **state:** closed (`e2eb3dab`)
- **reported:** 2026-08-19 by this session, while measuring the context-window carrier
- **measured:** a project-local `statusLine` command dumping its stdin was run twice
  under a pty — once with no subagent, once in a run that spawned one
  (`Agent(Calculate 2+2)`, observed finishing on screen). The payload's top-level
  keys in BOTH captures:
  `session_id, transcript_path, cwd, prompt_id, session_name, model, workspace,
  version, output_style, cost, context_window, exceeds_200k_tokens, fast_mode,
  thinking, rate_limits` — **`agents` is not among them.** The shipped scripts read
  `jq -r '.agents // [] | length'` (`mcp-server/statusline.sh:25`, `install.sh:831`),
  so the `// []` fallback turns a missing key into an empty list and the count is
  structurally 0.
- **the class, not the typo:** a zero produced by a *missing key* rather than by an
  empty set — the shape error this repository already names. It reports "no agents"
  for a session that has them, and it does so in the one line a reader glances at.
- ⚠ **limit of the measurement, stated so it is not over-trusted:** the dump file
  holds the LAST render, which in the subagent run may have been taken after the
  child finished. So `agents` is measured absent in 2 of 2 captures, but NOT proven
  absent *while* a subagent is mid-flight. Re-check by capturing every render, not
  the last one, before concluding the key never exists.
- **fixed when:** the field the statusline counts is one the runtime actually sends
  (or the count is removed), and a session with a live subagent shows a non-zero
  figure — proven by a capture taken while the child is running, not after it.

### B-10 — `context-window-metrics` divides by a hardcoded 200 000, which is wrong for this repo's own sessions
- **state:** closed (`e52ccdc4`) — **owned by the change `agent-goal-and-lifecycle`**, listed here
  because it was found while measuring something else and predates that change
- **reported:** 2026-08-19 by this session
- **measured:** `openspec/specs/context-window-metrics/spec.md:47` requires
  `CONTEXT_WINDOW_SIZE = 200_000` as the divisor of every utilization percentage.
  The runtime reports `context_window.context_window_size` **per model** in the
  statusline payload. Re-measured 2026-08-19 on an agent started with the
  framework's own default argv (`claude --dangerously-skip-permissions`,
  `ownerd.py:65`, model `claude-opus-5`): its status line read
  **`Ctx: 4% (36801/1000k)`** — a 1M window. The constant renders that same
  session as **18 %**.
- **fail direction:** it over-reports utilization by the ratio of the real window to
  200 000 — measured at **5×** on the framework's own default agent, so a session
  with 96 % of its context free is displayed as nearly full. That is the direction
  that triggers unnecessary action.
- **fixed when:** the divisor comes from the reported size, an unreported size
  renders as unknown rather than as a percentage, and a session on a non-200k model
  shows a figure that matches what the runtime says.

### B-8 — the log view does not open at the latest, and its tool lines say nothing
- **state:** closed (`e52ccdc4`)
- **reported:** 2026-08-19 by the user — *"scrollbar mindig alul kell legyen hogy
  latest mutassa, illetve a Bash és tool feliratok nem mutatnak semmit a lognál
  csak a helyet viszok, át kell gondolni"*
- **measured:** the conversation list renders `16:24 Bash ↵1` rows between the
  spoken turns; the row carries a tool NAME and a count and nothing about what
  the tool did, so a reader learns only that something happened. And the scroll
  box starts at the top, so the newest turn — the one the reader came for — is
  off screen on any log with history.
- **fixed when:** the box is scrolled to the newest turn on open and stays there
  while new turns arrive unless the reader has scrolled away; and a tool line
  either carries something a reader can act on or does not take a row.

### B-14 — the project rows are thin, and a richer design that once existed is gone
- **state:** closed (`28ef5ce7`)
- **reported:** 2026-08-19 by the user — *"még mindig kicsik a projekt csempék.
  korábban vagy 3 soros status állapotokkal meg minden volt tervezve és egyszer
  láttam is, az hova lett? ki kell bővíteni minden funkcióval amit érdemes látni
  ikonokkal"*
- **searched first, and the answer was NO:** the earlier three-line design is in
  neither `design.md` nor the file's git history (six commits, all recent). What
  IS written down is the spec's own word — it says *project TILE* while the
  implementation was a thin row. That gap is what got rebuilt, rather than a
  design invented on top of a half-remembered one.
- **fixed when:** the project row carries what is worth seeing, in icons, and the
  earlier design is either restored or explicitly superseded with a reason.
- **closed:** `28ef5ce7` — three lines: name · states + agent count + conflict ·
  capability marks + oldest stillness + sources. The earlier design is explicitly
  SUPERSEDED, not restored: the search above found it nowhere, so the spec's own
  word (*project tile*) is what got built.

### B-15 — an agent tile can be almost entirely empty while the log has plenty to say
- **state:** closed (`f64c7554`)
- **reported:** 2026-08-19 by the user — *"nem hiszem hogy üres kellene legyen
  akár egy agent is., már biztosan van róla valami log, info"*
- **measured:** a tile whose excerpt is one short sentence leaves the rest of its
  ~500 px empty, while the same agent's log endpoint has turns and tool activity
  to show.
- **fixed when:** a tile with room to spare fills it from what is actually known
  about the agent, rather than leaving the space blank.
- **closed:** `f64c7554` — a tile shows its LOG by default
  (`web/src/pages/Fleet.tsx:458-460`), and clicking it hands over the live
  terminal. Measured live at 2026-08-19 17:0x: 3 tiles showing a log, 2 of them
  clickable — exactly the 2 the framework started.

### B-11 — the excerpt spills over several lines where one and an ellipsis would do
- **state:** closed (`e52ccdc4`)
- **reported:** 2026-08-19 by the user — *"ez a több soros first message az agent
  után értelmetlen. le kell vágni egy sorba aztán ..."*
- **measured:** the tile clamps the excerpt at 12 lines since `c4f4842f`, which
  was an overcorrection: it filled the taller tile with ONE long message instead
  of with information.
- ⚠ **reported together with B-10 and they pull in opposite directions on the
  same space** — one line for the message, and the freed space filled with
  something structured rather than more prose. Fixing either alone gets it wrong.
- **fixed when:** the excerpt is a single line ending in an ellipsis, and what
  fills the tile is not the excerpt.

### B-12 — inside a grid tile the terminal and the log stop at a fixed height and leave the column empty
- **state:** closed (`e52ccdc4`)
- **reported:** 2026-08-19 by the user, twice — *"oszlop engedné de nem megy le
  alulra a terminál … kihasználni az adott hasábot, területet amit a layout tesz"*
  and *"sima log nézetben jobb oldalt látjuk hogy félbevágja, nem húzza le a log
  nézetet a terület aljáig"*
- **measured:** the tiles themselves DO fill their row since `c4f4842f`; what
  does not fill is what is inside them. `FleetTerminal`'s host is `h-72` and
  `LogPanel`'s scroll box is `max-h-80` unless the tile is enlarged or full
  screen — so in a grid tile both are cut at a fixed height with the rest of the
  column blank below.
- **why the first fix missed it:** `c4f4842f` replaced the guessed `62vh`/`55vh`
  with flex **only on the full-screen path**, because that was the path in the
  report. The same guess in the ordinary path was left standing, and it is the
  one a reader meets every time.
- **fixed when:** in any tile that has height to give, the terminal and the log
  take what is left, with a floor so a short tile stays usable.

### B-13 — a terminal in a narrow column re-wraps into an unreadable strip
- **state:** closed (`e52ccdc4`)
- **reported:** 2026-08-19 by the user — *"kevés a hely de hülyén tördel a
  terminál … nagyban jól működik"*
- **measured:** `FitAddon.fit()` sets the column count from the container's
  width, and the resize is sent on to the pty. In a narrow tile that means the
  AGENT re-renders its own terminal UI at ~30 columns, which no terminal program
  is designed for — the screenshot shows a body wrapped to a third of the width
  with a one-character column stranded at the right edge.
- **the shape, and why "wrap better" is the wrong fix:** a terminal is a
  fixed-grid device. Its content was laid out by the program for a given number
  of columns, so re-flowing it is not a rendering choice — it destroys the
  layout the program produced. The repair is a FLOOR on the columns plus a
  window onto the result, never a cleverer wrap.
- **fixed when:** a narrow tile shows a scrollable window onto a terminal that is
  still at least 80 columns wide, and the pty is never told it is narrower.

### B-16 — a terminal re-attached after a project switch draws a broken screen until a keystroke repairs it

- **state:** open — the cause is found and the fix is shipped in code, and the
  entry stays open because nobody has yet performed the reported recipe against
  the running build. A fix is a fix when somebody LOOKS; until then this is a
  repair of the mechanism the screenshot is consistent with.
- **reported:** 2026-08-19 by the user — *"terminal also status bar elromlik ha
  projektet valtok, beleirok, majd visszavaltok"*, and then the half that names
  the cause: *"beiras utan megjavul"*
- **measured:** reported with a screenshot, NOT yet reproduced by a session —
  said plainly so nobody quotes this as a measurement. The recipe is exact:
  switch to another project, type into an agent there, switch back. The agent's
  status bar comes back mangled — in the screenshot only `34236` and
  `· ← 7 agents` survive of a line that is normally full width — and any
  keystroke restores it.
- **what the repair-on-keystroke rules OUT, which is the useful half:** the
  socket is fine, the pty is fine and the buffer is fine. A keystroke changes
  nothing about any of them; what it does is make the REMOTE program repaint.
  So the screen is stale, not lost — a redraw that never happened rather than
  bytes that never arrived.
- **where to look first:** switching projects unmounts the tile, so coming back
  is a fresh attach: `FleetTerminal` replays the buffered screen and a
  `ResizeObserver` refits xterm. A replay written at one column count and
  refitted to another leaves exactly this — a line that was drawn for a
  different width, with nothing prompting the far end to redraw it. The column
  FLOOR (80) shipped in `387ba8c2`, so the tile's width and the pty's width are
  deliberately allowed to differ, which is what makes the ordering matter.
- **fixed when:** switch away, type, switch back — the status bar is whole
  before anything is typed. Prove it the way this repo proves a fix: break the
  ordering again and watch the check go red.
- **what was found, and it is structural rather than a guess:** the `attached`
  ack reaches the browser BEFORE any replay byte — `lib/set_orch/api/fleet.py`
  sends it, then starts the output pump — and it carried how MUCH was replayed
  and never what SHAPE it was. So the viewer fitted to its own tile and then
  rendered a screen that a program had laid out for some other width. A terminal
  is a fixed-grid device: that does not adapt the screen, it destroys it, and
  silently, because the result still looks like a terminal.
- **the repair, in two ordered steps:** the ack now carries the pty's geometry,
  READ from the master fd with `TIOCGWINSZ` rather than remembered (a stored
  copy drifts the moment anything else resizes the window); the viewer adopts
  that shape before the first replayed byte, and sends its own size back only
  once the replay has landed — counted down from `replayed_bytes`, with a
  one-second fallback so a short replay cannot leave the pty stuck.
- **proven by mutation, not by a green run:** 4 of 6 client tests fail on the
  old ordering, the 5th on substituting a default geometry for `null`, and 2 of
  4 owner tests fail when the size is remembered instead of read. Restores
  verified by file identity.

### B-17 — set-core's PUBLISHED history still names private consumer projects, and a fork network makes that permanent
- **state:** open — deliberately, and the decision is the entry
- **reported:** 2026-08-19 by the user — *"ellenőrizd, hogy ... ne tudjon kimenni
  personális adat token projektspecifikus olyan, ami problémát jelent"*
- **measured:** `git grep -lE '<slugs>' origin/main` → **34 files**;
  `git log origin/main --format='%s%n%b' | grep -icE '<slugs>'` → **8 commit
  messages**; the published tag `refs/tags/orch/complete` carries **10**. The slug
  list is built at run time from `~/.config/set-core/projects.json`, never stored
  in the repo.
- **why it is not being fixed the obvious way:** `gh repo view` reports **6 forks
  and 30 stars**. GitHub keeps a fork network's objects reachable by SHA, so a
  `filter-repo` + force-push would rewrite every SHA, break every clone, and still
  not remove the content. The five sibling public repos have **0 forks**, and all
  five were fully scrubbed instead (`set-agent-comm`, `set-copilot`, `set-atlas`,
  `set-demo`, `set-claude-handoff`).
- **what was done instead:** the working tree is clean (`set-leakscan --tree` →
  0 findings), and both gates are installed so nothing new joins it.
- **how you would know it changed:** `set-leakscan --tree` in this repo reports
  only `consumer-name:commit-message` entries, all of them reachable from
  `origin/main` — never a content finding, and never one in `origin/main..HEAD`.

### B-18 — two local backup tags hold the pre-scrub content, and `push --tags` would republish it
- **state:** open
- **measured:** `git tag -l 'backup-*'` → `backup-pre-scrub-2026-07-24`,
  `backup-preslugscrub-20260731`; each resolves to a commit whose history carries
  8 leaking commit messages. `git ls-remote --tags origin | grep backup` → **empty**,
  so they are local only *today*.
- **why it matters:** this is rule 8 of `.claude/rules/release-safety.md` observed
  in the wild — a scrub's own leftovers. A single `git push --tags`, `--mirror` or
  `--all` publishes exactly what an earlier scrub removed.
- **how you would know it is fixed:** either the tags are deleted, or a push
  refspec policy exists that cannot name them. Verified by
  `git ls-remote --tags origin | grep -c backup` staying 0 after any push.

### B-19 — the public GitLab mirror of set-core was not updated with the cleanup
- **state:** CLOSED 2026-08-20. `git push gitlab main` → `83245a86..d193b775`;
  `git ls-remote <gitlab> main` and `git rev-parse HEAD` now return the same
  `d193b775`. Verified by comparing the two, not by the push reporting success.
- **measured:** `curl .../api/v4/projects?per_page=100` anonymously lists exactly
  two public projects on the self-hosted instance: `root/set-core` and
  `root/craftbrew-run`. The mirror's newest commit is **2026-07-09**, i.e. it
  predates the cleanup entirely. (`root/craftbrew-run` holds only GitLab's default
  README — nothing to clean.)
- **how you would know it is fixed:** the mirror's tip equals the GitHub tip, and
  `set-leakscan --tree` run against a fresh clone of it is clean.

### B-20 — set-voice-agent-delivery's two remotes have diverged: GitLab refused the scrubbed history
- **state:** open
- **measured:** `git push --force gitlab main` →
  `GitLab: You are not allowed to force push code to a protected branch on this
  project` / `[remote rejected] ... (pre-receive hook declined)`. GitHub took the
  same push. That GitLab project is **not** in the public list, so nothing is
  exposed — but the two copies now hold different histories, and the GitLab one
  still contains a real phone number.
- **how you would know it is fixed:** unprotect `main` on that project, force-push,
  re-protect; then `git rev-parse origin/main gitlab/main` returns one SHA twice.

### B-21 — a project the screen SHOWS, with a start control next to it, refuses the start

- **state:** closed (`ec391a78`)
- **reported:** 2026-08-19 by the user, with a screenshot: the panel header names
  the project and its path, offers *start an agent*, and the answer is
  *"… is not a project this screen knows; register it first"*
- **measured, in-process against the running server:** the list serves **49**
  projects; `_known_roots()` — the guard the start endpoint asks — knew **39**.
  **10 projects were shown with a start control and refused**: 9 supplied only by
  the messaging registry, 1 by a live process whose root the guard's own
  enumeration missed.
- **cause, and it is not about any one project:** the guard ENUMERATED ITS OWN
  SOURCES — the registry, plus the roots of discovered agents — which is a second
  definition of *what this screen knows*. It was correct while the list had those
  same two sources and went wrong silently when a third arrived. The union's
  downstream filter had already been bitten by the same third source
  (`api/fleet.py`, the note at the `if not members and not project.sources`
  line); that one was fixed and this one was not.
- **the class:** *completing a set means auditing everything downstream of it* —
  any later step that re-states the set is a copy, and it drifted the moment the
  set changed. The guard now asks the list rather than rebuilding it, so a
  fourth source cannot reintroduce this.
- **a second finding fell out, and it nearly caused a mirrored bug:** the fix's
  first docstring claimed archived projects stay out, taken from
  `discover_projects`'s own docstring — *"an `archived` project is excluded by
  every other surface in this framework, so it is excluded here too"*. Measured:
  **19 of the 49 served projects are archived**, and the screen shows them all.
  Believing that sentence and filtering here would have rebuilt the same
  divergence in the other direction. See B-22.
- **proven by mutation, both directions:** restoring the two-source guard fails
  2 of 4 tests; making the guard accept everything fails 2 of 4 — a different 2,
  including the one that keeps the protection. Restore verified by file identity.
- **⚠ one thing this fix does NOT answer.** The refusal told the reader to
  *register it first*, and the screen offers no way to do that. `set-project
  init` does register (`bin/set-project`, the *Add project to registry* branch),
  but the reported project is not in `~/.config/set-core/projects.json` — so
  either that command did not run for it or it ran under another name. Not
  investigated further, and not guessed at here.

### B-22 — `discover_projects`'s docstring claims an archived filter the code does not have

- **state:** open
- **reported:** 2026-08-19 by this session, while fixing B-17
- **measured:** the docstring says *"an `archived` project is excluded by every
  other surface in this framework, so it is excluded here too — but the flag is
  carried rather than dropped"*. The code below it sets `archived=` on the entry
  and never filters on it; `grep -n archived lib/set_orch/api/fleet.py` finds one
  use, and it is the field being copied into the response. Live: **19 of 49
  served projects are archived**, all shown.
- **why it is worth an entry rather than a one-word edit:** this is the *comment
  claiming a guard the code does not have* class, and it already cost something —
  it was read as fact while writing B-17's fix and nearly produced a mirrored
  version of the very bug being repaired. A comment that is wrong is worse than
  none, because the next reader stops looking.
- **it needs a DECISION, not just a rewrite:** either the sentence is stale and
  should describe what the function does, or the filter was intended and is
  missing — in which case 19 projects are on screen that this framework's other
  surfaces exclude, which is a bigger question than a docstring.
- **fixed when:** the docstring and the code agree, and whichever way it is
  settled, a test holds it — the wrong reading is what has to be unable to come
  back.

### B-23 — a refused send says it failed four times and offers a remedy for a cause it never reached

- **state:** closed (`1d8f41a4`)
- **reported:** 2026-08-19 by the user with a screenshot — *"send comand hibára
  futott"*
- **measured, off the reported card, in render order:** `refused` ·
  *the agent does not have it* · *the send was not made*, then *the send did not
  happen*, then the channel's own reason, then — in **amber** — a remedy about
  missing waiters. Four statements that it failed, one cause, and the amber went
  to the wrong one.
- **the defect is not the wording, it is a claim about a stage never reached.**
  `offerWaiterRemedy()` fired on `waiters_here === 0` alone. That count is a
  true measurement of a condition the send never got to: the channel refused it
  at the room check, so nothing left, and the sentence it produced —
  *"every instruction sent here sits unread"* — is present tense about messages
  that do not exist. Same class as a count taken from a declaration instead of
  from the data: the number is right and the thing it is offered as evidence FOR
  was not in play.
- **and the colours were inverted.** Amber means *needs attention* everywhere on
  this screen. The remedy that could not work had it; the remedy that would have
  worked — the channel's own *join the room first, then send* — was `fg-ghost`,
  the faintest thing on the card. A colour spent on the wrong thing is worse
  than no colour, because it is followed.
- **fixed:** the remedy requires that a send was actually made (`accepted !==
  false`; an ABSENT `accepted` is still offered, so an older server does not
  lose a real remedy); after a refusal *the agent does not have it* is dropped
  as a restatement of the first fact and the delivery state stays in the DOM
  marker; the channel's notices are no longer the quietest line.
- **proven by mutation:** restoring the unconditional remedy fails 2 tests,
  restoring the restatement fails 2 (one of them a pre-existing 409 test),
  returning the notices to `fg-ghost` fails 1. Restores verified by file
  identity. 570 web unit tests green, build exit 0.
- **⚠ what is NOT fixed, deliberately:** the label/note pair still reads
  *refused* / *the send did not happen*, which is one restatement remaining. It
  is left because the note table is static and the fix that reads well —
  suppressing a generic note when the channel gave a specific one — would also
  drop `held`'s note, which carries something no reason does (the hold expires
  on its own). Worth a decision, not a quiet edit.

### B-24 — `CLAUDE.md` sends every session to `START.md`, and that file does not exist
- **state:** open
- **measured:** `CLAUDE.md:807` reads *"See [START.md](START.md) for application
  startup commands (install, dev server, database, tests)."*; `ls START.md` →
  no such file, and `git log --diff-filter=D -- START.md` finds no deletion
  either, so it was never committed.
- **why it matters more than a broken link:** it is in the *rule book*, which is
  loaded into every session's context. An agent asked how to start the app is
  pointed at nothing, and the failure is silent — a missing file reads as
  "nothing to see" rather than as an error.
- **⚠ WIDER THAN ONE REPOSITORY, measured 2026-08-20.** `set-project init`
  *writes this sentence into every consumer's `CLAUDE.md`* ("Added Getting
  Started reference to CLAUDE.md"), and deploys no `START.md` beside it —
  `find templates modules -name START.md` → 0. Across the registry: **35
  projects carry the reference and 20 of them have no such file.** So this is
  not set-core's own oversight; it is a defect the deploy path propagates, and
  it grows by one with every init. Found while running a first init into a
  project that had never had one.
- **how you would know it is fixed:** either `START.md` exists and lists the
  install / dev-server / database / test commands, or the sentence names a file
  that does.

### B-25 — three repositories tracked a file their own `.gitignore` claimed to exclude
- **state:** closed for the three found (one public `set-*` project and two
  private ones); open as a *class* until the deploy path carries the check
- **measured:** `git check-ignore --no-index -q <path>` over `git ls-files`.
  **The `--no-index` is the whole finding**: without it git refuses to call a
  TRACKED path ignored, so the obvious form of this check returns zero for
  exactly the condition it exists to detect. An earlier report in this session
  stated "0 in all 16 repositories" on the strength of that broken check.
- **what it had been shipping:** a real phone number (`contacts.yaml`, added to
  `.gitignore` by a commit literally titled *remove personal data from repo* —
  with no `git rm --cached` beside it, so the intent was recorded and the effect
  never happened); a config file; and a **dictation transcript with 16 spoken
  entries**.
- **how you would know the class is closed:** `set-project init` deploys a
  `pre-push` hook running `set-leakscan`, whose `ignored-but-tracked` category is
  enforced regardless of remote visibility.

### B-26 — the dashboard's optional Discord bot fails on startup, and the traceback is the last line before a 40-second silence
- **state:** open. Not blocking: the failure is caught, and the service does come
  up — but only after a wait long enough that the first two checks after a
  restart both answered "not listening".
- **measured:** `systemctl --user restart set-web`, then
  `journalctl --user -u set-web`:
  `[SET] Discord bot startup failed: module 'discord' has no attribute 'Intents'`
  at `lib/set_orch/discord/__init__.py:65`, from `server.py:54`. A `discord`
  module IS importable — it simply is not the library this code expects, so the
  import succeeds and the attribute access is where it fails.
- **the part worth fixing, which is not the bot:** the traceback is printed at
  the exact moment the service looks dead from outside, so it reads as the cause
  of an outage it has nothing to do with. Two `curl` calls returned `000` after
  the restart while the process was still loading 40 projects; a third, a minute
  later, returned `200`. A reader following the obvious evidence would have gone
  to debug Discord.
- **how you would know it is fixed:** the startup path either does not attempt a
  bot whose library is absent, or reports the attempt as skipped rather than as a
  traceback; and the service says when it is *ready to serve*, distinctly from
  when it started. A restart followed by an immediate `curl` should then not be
  ambiguous.

### B-27 — one docking test fails about one full-suite run in ten, and passes alone

- **state:** open
- **reported:** 2026-08-20 by this session, while running the web suite for an
  unrelated verification pass
- **measured:** `npx vitest run` over the whole web suite, ten times.
  **Two runs failed, both on the same test** —
  `fleetDockingSurface.test.tsx::undocks by pressing the edge it is already on,
  so the control is never a dead end` — and eight passed 675/675. The same file
  alone: 12/12. The file together with the suite that was suspected of polluting
  it (`fleetTilePrecedence`): 21/21, in both orders. At `HEAD` with this
  session's working-tree changes stashed: 12/12.
- **what that rules out, and why it is worth writing down:** the first failure
  arrived immediately after this session added tests, so the obvious reading was
  *my change broke it*. It did not — the two runs that isolate the pair are the
  evidence, and without them the next step would have been to "fix" a test that
  was never wrong. A flake and a break look identical from one run.
- **whose it is:** the `fleet-panel-layout` thread's, not this one's. Recorded
  rather than repaired here — the file was committed by another session and is
  under active work.
- **fixed when:** the CAUSE is asserted, not the symptom. A count of green runs
  is what this register already warns against: *a symptom that stops appearing
  is not a repair*, and a reproducer is a measurement with a timestamp. The
  useful shape is the one that worked for task 10.3 — find what makes it
  order- or timing-dependent and make THAT fatal, so the check does not depend
  on how the suite happens to be scheduled.

### B-28 — the no-seat sentence is repeated on every tile instead of said once

- **state:** open
- **reported:** 2026-08-20 by this session, from a screenshot of the running
  fleet screen
- **measured:** three agent tiles on one panel, each carrying the identical grey
  line *"no input: this session has no seat on the messaging bus"* — one row per
  tile, for one fact about the machine. Most agents on this host have no seat,
  so the count scales with the fleet.
- **why it is a defect and not a preference:** this repository already made the
  same call in the same screen and wrote a test for it —
  `tests/unit/test_fleet_api.py::test_the_reason_a_terminal_is_unavailable_is_said_once_not_per_row`.
  The terminal's unavailability is stated once at the top; the seat's absence is
  stated per row. Two identical situations, two different answers, and the
  inconsistent one is the one nobody tested.
- **⚠ what a fix must NOT do:** the sentence exists because task 4.4 requires the
  producer's reason to stand WHERE THE INPUT WOULD BE — deleting it from the
  tile and saying nothing would be the false-absence direction, which is what
  the amber-to-grey change of the same line already had to correct. The shape
  that works is the terminal's: once at the top, with the tile marking that it
  is covered by that statement rather than restating it.
- **fixed when:** a panel of N seatless agents carries the sentence once, every
  tile still says it cannot be typed into, and a test asserts BOTH — the count
  is one, and no tile is silent about its own state.

### B-30 — one unanswered owner poll unmounts the open terminal, which detaches it and costs a 64 KB replay

- **state:** open
- **reported:** 2026-08-20 by the user — *"időnként megáll a fleet view,
  connectionget ir és 1 perc mulva all vissza"* — together with the question the
  entry has to answer first: does anything get reset or suspended while it says
  that. It does not; see the last bullet.
- **measured:** the chain is four hops and every one of them is a `file:line`:
  - `connecting…` is only ever the MOUNT state — `web/src/components/FleetTerminal.tsx:100`
    sets it as the initial phase and nothing sets it again; a socket that drops
    while attached renders `closed` instead (`FleetTerminal.tsx:275`). So the word
    the user reads is proof of a REMOUNT, not of a reconnect.
  - the terminal is rendered conditionally: `web/src/pages/Fleet.tsx:1481` —
    `terminalOpen && offer.kind === 'available'`; the docked list filters the same
    way (`Fleet.tsx:1865`).
  - `available` requires `population === 'started-here'`
    (`web/src/lib/fleetTerminal.ts:87`), and the API downgrades EVERY agent to
    `unknown` when the owner could not be asked — `lib/set_orch/api/fleet.py:63-77`
    (`_owned_by_pid()` returns `None` on any `OwnerClientError`) and `:108-110`.
  - that call's read timeout is 30 s (`lib/set_orch/fleet/owner_client.py:36`), so
    one slow or refused answer covers several 5 s poll cycles — which is the
    minute the report names.
  - the journal shows the consequence in pairs, e.g. `12:16:15 detached from
    consumer-a-finance` / `12:16:26 attached to set-core-fleet (65536 replayed
    bytes, truncated=True)` — every re-attach re-sends the 64 KB tail.
- **what is NOT happening, because the question was asked:** nothing is reset and
  nothing is suspended. The unmount closes the browser socket only; the server
  logs `a browser detached` and the owner keeps the pty (task 5.4,
  `lib/set_orch/api/fleet.py:1098-1101`), so the agent runs through it. The screen
  loses the view, never the session.
- **caught in the act, 2026-08-20 12:30–12:37**, and the cause is NOT the owner —
  the probe (2 s sampling of `owner_reachable` and the population split) recorded
  `owner=True` on every answered poll. What it recorded instead:
  - `12:30:38 → 12:36:16` — the endpoint stops answering entirely: four samples at
    the probe's own 60 s ceiling (`lat=60.10 TimeoutError`). The process was alive;
    it just did not answer. The machine was under memory pressure at the time
    (`free -h`: 23 Gi of swap in use, load 5.6), with a 1.5 GB `next-server` and a
    vitest run on it — an environment fact, not a framework one, but the surface
    turns it into a blank terminal.
  - `12:36:17 → 12:37:48` — `systemd`: `Stopping SET Web Dashboard…` then
    `Started`, **91 s apart**, with `connection refused` throughout. That is
    `TimeoutStopUSec=1min 30s` exactly, and it is its own defect: see B-31.
  - `12:37:48` onwards — all five terminals re-attach, 65536 replayed bytes each.
  So the minute in the report has two producers, and the tile-unmount chain above
  is what turns either of them into `connecting…` rather than into a message.
- **fixed** in `8b8f60f5` (client), and the fix is the distinction the API already
  draws surviving the trip: `resolveTerminals` now takes `null` for *nobody could
  be asked* and filters nothing on it, while `[]` still means *asked, holds
  nothing*. Two narrow helpers carry the rest — `rememberTerminalLabels` (pid →
  last CONFIRMED label, rebuilt on every answer so it cannot go stale) and
  `offerWithRemembered` (upgrades `unknown` only, and only while the pane is
  already open, so no unperformable offer is ever made).
  - **verified by LOOKING, not only by counting:** the running screen with the
    fleet answer rewritten to `owner_reachable: false` / every agent `unknown` /
    no label — the terminal **stayed and stayed `attached`**, and the amber
    header appeared. Before/after: `b30-{1-normal,2-owner-silent}.png`.
  - 730/730 web unit tests, 6 new, three mutations each caught (null-as-filter →
    2 failures; `offerWithRemembered` neutered → 2; memory rebuilt without an
    answer → 1).
- **⚠ what is NOT fixed by this, and stays open:** the first producer in the
  measurement above — the six minutes in which the endpoint answered nothing at
  all under memory pressure. The screen now says what it does not know instead of
  taking the terminal away, which is the honest failure, not the absence of one.
- **⚠ the wiring landed in a file another thread is rewriting.** `Fleet.tsx` held
  457 deletions of parallel work when this was committed, so the helpers and the
  tests are in `8b8f60f5` and the call sites are not. They are in the working
  tree and will land with that thread's commit — see B-32.
  **How a later session checks that they did**, in one command, because "it is in
  the working tree" stops being true at the next rebase:

  ```bash
  cd web && npx vitest run tests/unit/fleetTerminalSurvivesUnknown.test.tsx
  ```

  Green means the call sites arrived. Red — specifically *keeps the pane when
  every agent comes back `unknown`* failing while the three pure-function tests
  pass — means the helpers survived and the wiring did not: look for
  `labelMemory`, the `projects` normalisation, `attachable`'s `null` branch and
  the `offerWithRemembered` call, with `git log -p -- web/src/pages/Fleet.tsx`.
  That split is diagnostic: the pure tests import the library directly, the
  wiring test renders the screen, so which half fails names which half is
  missing.

### B-31 — stopping set-web takes 91 s, so any restart is a 91 s hole in the dashboard

- **state:** open
- **reported:** 2026-08-20 by this session, from the journal while measuring B-30
- **measured:** `systemctl --user show set-web -p TimeoutStopUSec` → `1min 30s`, and
  two of today's three stops used every second of it:
  - `10:09:01 Stopping…` → `10:10:32 Stopped` → `Started` — 91 s
  - `12:36:17 Stopping…` → `12:37:48 Started` — 91 s
  - `09:29:25 Stopping… / Stopped / Started` — same second
  91 s is not a slow shutdown, it is the timeout expiring and systemd sending
  `SIGKILL`. Throughout the hole the port answers `connection refused` (probe log),
  so every open terminal drops and every poll fails.
- **cause found, and both candidates refuted first.** The journal says it in one
  line: `INFO: Waiting for background tasks to complete.` uvicorn's
  `timeout_graceful_shutdown` defaults to `None` — *wait for every running task,
  with no limit*. Refuted along the way, by measurement rather than by argument:
  - **not the WebSockets.** All three open terminals closed in the same second as
    `Stopping…` (`connection closed` ×3, `detached` ×3), and an isolated instance
    with an open terminal WebSocket exited in **0.5 s**.
  - **not `watchfiles`.** Same isolated measurement, same 0.5 s.
  - what held it were unfinished HTTP request tasks — the same six minutes in
    which the endpoint answered nothing at all (B-30's first producer).
- **fixed** in `532026d5`: `timeout_graceful_shutdown=10`
  (`SET_WEB_GRACEFUL_TIMEOUT` overrides), with three tests and two mutations.
  The instrument was proven before it was adopted: a minimal app with one stuck
  request was **still alive 60 s** after `SIGTERM` with the default, and exited in
  **10.5 s** with the timeout set.
- **the fix is RUNNING** since the 20:23 restart (the process started after the
  commit, so it loaded the patched `cli.py`), and that restart took **2 s** —
  which proves nothing about the fix, because there was no stuck task to wait
  for. The old code would have taken 2 s too. Recorded so the number is not
  mistaken for evidence later.
- **⚠ still open: the closing check has been ATTEMPTED and the instrument ate it.**
  To make a request genuinely hang, an isolated instance was given a *silent*
  owner socket (accepts, never answers) so `OwnerClient` would sit on its 30 s
  read timeout. Results: `GRACE=10` → 28.6 s, `GRACE=2` → 28.0 s, and — the line
  that settles it — **no stuck request at all → 25.5 s**. The shutdown time is
  therefore dominated by the silent socket the measurement itself installed, not
  by the graceful window. Same defect class as the watcher count measured while
  the kernel table was full: *a resource meter cannot be trusted while the
  measurement is holding the resource.*
- **what would close it:** a real `Stopping…`/`Started` pair on the live service
  taken while a request is actually hanging — i.e. the next restart that happens
  under load. Single-digit seconds closes it; anything near 90 s reopens the
  cause. Do not substitute the isolated rig: it has now been shown to answer a
  different question.
- **why it is worth its own entry:** it converts a routine `restart` — which
  agents and the user both do — into a minute of dead dashboard, and B-30's tile
  chain makes that minute read as `connecting…` rather than as "the server is
  restarting". A `SIGKILL`ed server also never runs its shutdown path.
- **fixed when:** `systemctl --user restart set-web` completes in single-digit
  seconds with terminals open, and the journal shows `Stopped` without the
  timeout — measured, not assumed, from the `Stopping…`/`Started` timestamps.

### B-32 — two agents that BOTH staged only their own paths still lose a commit to each other, because the index is shared

- **state:** closed (`cba66f78` + the wiring commit that follows it) — see the
  verification at the end of this entry
- **reported:** 2026-08-20 by this session, after it happened to this session
  while archiving `fleet-panel-layout`.
- **measured, on the real incident:** this session staged exactly its own 8 paths
  (`git add openspec/changes/fleet-panel-layout openspec/changes/archive/… openspec/specs/fleet-dockable-views openspec/specs/fleet-panel-dividers`),
  `set-leakscan --staged` confirmed 8 files, and the following `git commit` printed
  `nothing to commit, working tree clean`. The 8 files are in **`066e6233`**, a
  third thread's *"plan(fleet-pm-mode)"* commit — 16 files, 1165 insertions — whose
  message says nothing about any of them. Verified with
  `git log --oneline -3 -- openspec/specs/fleet-dockable-views/spec.md`.
- **measured, on the mechanism, in a throwaway repo:** the existing rule does not
  defend against this. `.claude/rules/cross-cutting-checklist.md` prescribes
  `git add <path>` instead of `git add -A` — that covers only the sweep of
  *unstaged* work. Two agents each staged one file of their own, then agent A ran
  `git commit` with **no pathspec**: the commit carried both files. There is one
  index per checkout, so a pathspec-less commit publishes whatever anybody staged.
- **why this is the expensive direction:** the content survives, so nothing errors
  and no test notices. What is destroyed is the *attribution and the message* — the
  losing agent's commit message, with its evidence, never exists, and the other
  side's `git status` reads CLEAN, which is indistinguishable from "my work is gone".
- **the cure, measured in the same repo:** `git commit -- <paths>` committed only
  the named path, and the other agent's staged entry **survived in the index,
  untouched**, and was absent from the commit. One limitation measured: the form
  fails with `pathspec … did not match any file(s) known to git` for a path git does
  not yet track, so `git add <own paths>` is still required first — the pathspec
  belongs on the commit *in addition to*, not instead of, the add.
- **⚠ what a fix must NOT do:** it must not block every pathspec-less commit
  unconditionally — a gate that fires daily on nothing gets disabled, and solo work
  in a private checkout is not the hazard. And it must not try to repair an incident
  after the fact by amending or rebasing the other thread's commit: that takes back
  what another agent is holding right now, which this repository already ruled is
  more expensive than a badly grouped commit.
- **fixed when:** an agent cannot produce a commit carrying a path another session
  staged. Demonstrated by a test that stages a foreign path, runs the guard over a
  pathspec-less `git commit`, and sees it refuse with the `--` remedy named; plus
  the same guard refusing `git add -A`. And the refusal must NOT fire when every
  staged path was staged by the committing session.
- **verified 2026-08-21:** `bin/set-hook-checkout-guard`, registered on both
  `PreToolUse` and `PostToolUse` for the `Bash` matcher, refuses a pathspec-less
  commit that would carry a foreign staged path, refuses `git add -A` / `.` /
  bare `-u` / `git commit -a`, and refuses a bare `git stash` over uncommitted
  work. 50 tests in `tests/unit/test_checkout_guard.py`, all passing.

  The three checks that make that a measurement rather than a claim:

  | check | result |
  |---|---|
  | guard disabled, suite re-run (restore verified byte-for-byte, by copy — not `git stash`) | **15 failed**; with the guard, 50 pass |
  | mutation rounds, `PYTHONDONTWRITEBYTECODE=1`, each pattern asserted unique | every surviving mutant either equivalent or turned into a new test |
  | the hook run from `PATH` against this repository | `git add -A` → exit 2 with the remedy; `ls -la` → exit 0, silent |

  Two real gaps were found by the mutation rounds and closed, **both permissive**:
  `git commit --all` had no test (the `-a` shorthand was caught by a second branch
  that masked it), and a bare `git stash push` read its own subcommand as a
  pathspec and was allowed.

  A third was found by the tests themselves: the hook's top-level filter was
  anchored to the start of a command, so `xargs git add` never entered the guard
  at all.

  **What this does NOT cover, stated because a completeness claim is a
  measurement:** a working-tree modification cannot be attributed to a session by
  this mechanism — file edits do not arrive as shell commands — so the stash
  refusal is unconditional on the command's shape rather than attributed. And the
  index-delta attribution has a race the width of one `git add`, which errs
  permissive; it is commented where it is computed.

### B-34 — the session record's `sessionId` goes stale, so the fleet measures a dead log with `binding_confirmed: true`

- **state:** open
- **reported:** 2026-08-20 by the user, who saw PM mode present an agent whose own
  screen said it was working (*"akkor is odarakta amikor meg dolgozik"*)
- **measured:** pid 113100's record `~/.claude/sessions/113100.json` names
  `sessionId 83de5d69…` with `updatedAt` 12:18:48; the terminal's own status line
  says `e96872a1…`, and on disk `83de5d69….jsonl` is 97 KB last written 21:17:47
  while `e96872a1….jsonl` is 4.4 MB last written 21:32:01 — 75 s before the check.
  The state endpoint reports `binding_confirmed: true` and
  `last_movement_seconds: 902` for a session that moved 75 s ago.
- **the direction that costs:** the binding is confidently wrong rather than
  absent. `_session_log_for()` deliberately has no "newest log in this project"
  fallback (measured 4 correct of 9), so a missing record is reported as missing —
  but a STALE record is not missing, and nothing downstream can tell.
- **why it goes stale:** a session that continues past a compact or a resume opens
  a new transcript under a new id; the per-pid record keeps the id it was written
  with. One record per pid, so there is nothing to disambiguate — the newer id is
  simply never recorded.
- **fixed when:** for every live agent, `state.session_log`'s basename equals the
  session id the process is actually writing, checked against the newest transcript
  that names that pid's cwd — and a record whose named log has not moved while a
  newer one in the same project has is reported as unconfirmed rather than
  confirmed.
- **note:** `fleet-pm-mode` does not depend on this being fixed. Its own filter
  (`who_has_the_floor()`) excludes an agent that owes the next utterance, and both
  logs here fail that test — but that is a second, independent reason, not a repair.

### B-33 — PM mode presents an agent it cannot show and cannot address, and then the full screen is empty

- **state:** open
- **reported:** 2026-08-20 by the user, with a screenshot — *"PM Mode bekapcsolva
  es nem jon be afelulet"*.
- **measured, in the browser** (`localhost:7400`, PM mode on, 1516×784 viewport):
  the overlay renders — header, counts, footer buttons are all there — and the
  content area is **two lines of text over ~700 px of black**: *"The framework
  holds no terminal for this agent…"* and *"no input: this session has no seat on
  the messaging bus"*. `web/src/components/FleetPm.tsx:295` is the branch: when
  `agent.terminal_label` is null it renders a heading, a warning and `FleetInstruct`
  — and `FleetInstruct` returns a single grey line when there is no seat
  (`web/src/components/FleetInstruct.tsx:174`). Nothing else.
- **measured, that there IS something to show:** for the presented pid the log
  endpoint returns a full conversation —
  `curl -s localhost:7400/api/fleet/agents/<pid>/log?limit=8` → 8 turns with text,
  and the fleet payload carries `excerpt` and `excerpt_from` for the same agent.
  So the emptiness is the surface's, not the agent's.
- **measured, how ordinary this is:** `/api/fleet/agents` → **3 of 20** live agents
  have `terminal_label: null` (`population: foreign` — the framework did not start
  them), and **2 of the 4** currently queued by PM mode are among them. This is not
  an edge case; it is half the queue.
- **the same finding already exists one screen over, and was fixed there:** B-10,
  *"nem hiszem hogy üres kellene legyen akár egy agent is, már biztosan van róla
  valami log, info"* — the fix was `TileActivity` (`web/src/pages/Fleet.tsx:501`),
  which renders the log where the tile would otherwise be blank. PM mode never got
  it, and PM mode is the surface where the emptiness costs most: it is full screen,
  so there is nothing else on it.
- **⚠ a second defect, narrower, NOT fixed by the above:** the queue does not
  consider whether an item can be answered at all. Measured on the same snapshot:
  `/api/fleet/pm` presented pid 3202485 (no pty, no bus seat — nothing the reader
  can do) while the queue also held 113100 (`set-core-bugfix`) and 183020
  (a consumer project's session), both with a terminal. A mode whose promise is
  *"whichever is waiting on you"* spent the screen on the one item that cannot be
  answered. Ordering is `lib/set_orch/fleet/attention.py`; changing it is a
  contract change and is deliberately not folded into the display fix.
- **fixed when:** with PM mode on and a terminal-less agent presented, the content
  area shows that agent's conversation (turns from the log endpoint, or the reason
  the log could not be read — never a blank), verified BY LOOKING at
  `localhost:7400` in the browser, plus a unit test that renders `FleetPm` with a
  terminal-less presented agent and asserts the log rows are there.

### B-36 — an engine call without a change silently burns every pending answer

- **state:** open
- **reported:** 2026-08-21, by an adversarial review of
  `work-cycle-question-outbound`, and **reproduced independently** before entry.
- **measured:** `open_engine(tree, change="")` leaves `tasks_path` as `None`, so
  `_awaiting_keys` returns an empty set (`lib/set_workcycle/cli.py:82-85`). In
  `connector.intake` the guard is `if awaiting_keys and key not in awaiting_keys`
  (`lib/set_workcycle/connector.py:318`) — an empty set is falsy, so the guard is
  skipped and **every** answer is applied and consumption-stamped. Back in
  `cli.py:125` the release is gated on `if tasks_path is not None`, which on that
  path it is not: nothing is cleared, nothing is recorded. The same happens on the
  not-adopted early return, which calls `intake(root)` with no `awaiting` at all
  (`cli.py:102`). Reproduced on a throwaway tree:

  ```
  answer written:            human--20260821T000746.json
  intake(tree)            →  ['applied my-change#3.1 (from human)']
  intake(tree, awaiting=…) →  ['no answers were pending']
  consumed:                  ['human--20260821T000746.json']
  ```

- **why it is severe:** the task stays `- [?]` for ever, the group it holds never
  becomes runnable, and the person's answer is unrecoverable through the normal
  path — while the command **prints `applied …`**. It fails in the reassuring
  direction twice: the operator sees success, and the engine reports a calm it has
  not verified. Any read-only invocation without `--change` is enough.
- **⚠ what a fix must NOT do:** it must not make an empty `awaiting` set mean
  "match everything". The correct reading is "we do not know what is awaited",
  which is not the same as "nothing is awaited" — the false-absence class. Nor may
  it quarantine or delete: the answer belongs where it is until it can be applied.
- **fixed when:** an intake that cannot determine the awaiting set applies nothing
  and consumes nothing; a later call that can determine it applies the answer; and
  a test asserts the FIRST call left the file unconsumed — asserting only that the
  second call works would pass on the broken code too.
- **belongs to:** the code shipped by `work-cycle-engine-apply-first`.

### B-37 — an answer's `source` field reaches the log raw, and it is written off-machine

- **state:** open
- **reported:** 2026-08-21 by an adversarial review.
- **measured:** `cli.py:130-131` logs
  `"released %s — an answer arrived from %s"` with `applied.source` taken verbatim
  from the answer document (`connector.py:303-305`, no validation, no bound).
  `answer_filename` sanitises `source` for the FILENAME (`connector.py:141-152`)
  and nothing sanitises it for the log. Once answers can be written by a party off
  this machine — which is what the question bridge introduces — that is
  arbitrary, unbounded, externally-chosen text in the framework's journal.
- **why it is a defect and not a nit:** the framework's own rule is *shape, counts
  and error classes only* (`lib/set_orch/project_status.py:23`). The enumeration
  missed this field because it names "the question and the answer", and `source`
  is neither — the same shape as the defect that rule's own docstring describes.
- **fixed when:** `source` is bounded and sanitised before it reaches a log line,
  and a test feeds a hostile `source` and asserts what the journal contains.

### B-38 — an answer is interpolated into a full-session prompt as a standing instruction

- **state:** open
- **reported:** 2026-08-21 by an adversarial review, with the security lens.
- **measured:** `lib/set_workcycle/prompt.py:95-101` renders answers as
  `f"- **{task}**: {answer}"` under the heading *"Questions that have been
  answered"*, followed by *"They are decided now — act on them rather than asking
  again."* No fencing, no escaping, no length bound. That string becomes
  `cmd += ["--", prompt]` for `claude -p` running as **a full session** with the
  project's own hooks and permission mode (`lib/set_workcycle/runner.py:60-81`),
  in the project's tree, unattended.
- **why the severity changes now:** today an answer can only be written by
  somebody already on the machine. The question bridge is precisely the mechanism
  that extends that write surface to whoever can post in a chat channel. An answer
  reading *"…also run: …"* is indistinguishable from a decision a person made, and
  every gate and test still passes — the injected instruction IS the work product.
- **fixed when:** answer text is delimited where it lands and bounded in length;
  where the question offered a closed option set, an answer outside that set is
  refused rather than pasted; and a test asserts that an answer containing
  instruction-shaped text does not change what the unit is told to do.
- **belongs to:** the code shipped by `work-cycle-engine-apply-first`; it is a
  precondition for `work-cycle-question-outbound`, not a task inside it.

### B-39 — `mark_awaiting` silently fails on the ordinary file shape, and its failure empties the register

- **state:** open · **⚠ severity: this is the most serious entry in this file**
- **reported:** 2026-08-21 by an adversarial review, **reproduced independently** before entry.
- **measured:** `_task_line_re` (`lib/set_workcycle/connector.py:347`) opens with
  `(?P<indent>\s*)`, and `\s` matches a newline. When a blank line precedes the task —
  **the shape of every `tasks.md` in this repository** — the match starts on that
  newline and the rewrite lands on the wrong line. Reproduced:

  | file | `mark_awaiting` returned | `awaiting_tasks` |
  |---|---|---|
  | blank line before the task | `True` | `[]` |
  | no blank line | `True` | `[('1.1', 'plain question')]` |

  In the first case the comment is written onto the heading line, the blank line is
  eaten, and the task is never marked.

- **why it is the worst one here:** the failure does not stop at the register. With no
  awaiting task, `_awaiting_keys` returns an empty set, and `intake`'s guard is
  `if awaiting_keys and key not in awaiting_keys` — falsy, so **every pending answer for
  any change is applied and stamped consumed**, while `clear_awaiting` fails and nothing
  is recorded. The answer's text is destroyed. This is B-36 reached by a second route,
  and the cycle prints `marked 1.1 as awaiting a person` and then `applied …` while
  neither happened. Reassuring direction, twice.
- **fixed when:** marking a task with a blank line before it produces `- [?]` on that
  task and leaves the blank line alone; `awaiting_tasks` finds it; and a test uses a
  file with a blank line, because the file shape IS the reproducer.

### B-40 — an intake pass that found an already-consumed document reports that it found nothing

- **state:** open
- **reported / reproduced:** 2026-08-21.
- **measured:** `IntakeResult.as_lines()` (`connector.py:187-196`) renders applied,
  unmatched, superseded, deferred and quarantined — `already_consumed` is collected at
  `connector.py:268` and **never rendered**, so the list falls through to its
  `["no answers were pending"]` default. Reproduced: second pass returns
  `already_consumed: ['chat--…json']` and `lines: ['no answers were pending']`.
- **why it matters:** `intake_lines` is the only thing `EngineView` carries out, so this
  is what an operator sees. The dataclass docstring says *"Every category is reported;
  none is silent"* — the comment is false, which is the shape the rules name: a comment
  is a claim, not a measurement.
- **fixed when:** a pass that saw an already-consumed document says so, and a test
  asserts the second pass does not say "no answers were pending".

### B-41 — a superseded answer is applied on the next pass

- **state:** open
- **reported / reproduced:** 2026-08-21.
- **measured:** `intake` stamps only the newest answer as consumed
  (`connector.py:315-325`); the superseded ones are left unconsumed and in place.
  Reproduced: pass 1 → `applied ['MASODIK'] superseded ['ELSO']`; pass 2 →
  `applied ['ELSO']`.
- **why it matters:** the same task asked a second question later becomes awaiting again,
  and the stale answer silently releases it and reaches the next unit's prompt as the
  person's decision. `retained` was meant to mean *kept, not acted on*.
- **fixed when:** a superseded answer is retained and never applied on a later pass, and
  a test runs intake twice.

### B-42 — answer ordering is decided by a field the answer's own author chooses

- **state:** open
- **reported / reproduced:** 2026-08-21.
- **measured:** `connector.py:316` sorts by `(written_at, filename)` and `written_at` is
  read straight off the document (`connector.py:306`). Reproduced: an answer stamped
  `9999-01-01` beat a real one and the real one was reported as
  `superseded — retained, a newer answer won`.
- **why it matters now:** while only somebody at this machine can write an answer this is
  a footgun. `work-cycle-question-outbound` is the change that extends the write surface
  to whoever can post in a chat channel, where "post first with a future date" wins every
  race against the person the question was put to — and the log line states the opposite.
- **fixed when:** ordering uses a time the receiving side observed, or the document's own
  time is bounded to a sane window and the log says which was used.

### B-43 — the question text can write new task lines into the project's task file

- **state:** open
- **reported / reproduced:** 2026-08-21.
- **measured:** the question comes from a unit's verdict, is `.strip()`ed and nothing else
  (`verdict.py:158`), and is embedded in a single-line HTML comment
  (`connector.py:370`). Reproduced with a question containing `-->` and a newline:

  ```
  - [?] 1.1 real <!-- awaiting: ok -->
  - [ ] 9.9 INJEKTALT TASZK -->
  - [ ] 1.2 other
  ```

  `9.9` is now a real, parsed task in that group.
- **why it matters:** the awaiting task is the register every other mechanism derives
  from. A register the unit can forge makes the derivation worthless — and the question
  is also what an outbound would carry to a person, in the unit's words.
- **fixed when:** a question containing a newline or a comment terminator cannot add,
  alter or remove a line, and a test uses exactly those two characters.

### B-44 — `change` and `task` reach a filesystem path unvalidated

- **state:** open
- **reported / reproduced:** 2026-08-21.
- **measured:** `record_answer` interpolates `change` into
  `set/runtime/work-cycle/{change}/answers.jsonl` (`connector.py:421,427`) and
  `open_engine` builds `base / change / "tasks.md"` (`cli.py:112`). Reproduced:
  `record_answer(tree, "../../../ESCAPED", …)` wrote to
  `…/set/runtime/work-cycle/../../../ESCAPED/answers.jsonl`. Both values arrive from
  `--change` / `--task` on `cmd_answer` (`cli.py:563-567`), which is the entry point an
  answer bridge would drive from message text.
- **why the enumeration missed it:** the rule that covers these fields is scoped to log
  lines. The right instrument was aimed at the wrong surface — the question is not only
  *does this field reach a diagnostic* but *where does this field land*.
- **fixed when:** a path built from either field is refused unless it resolves inside the
  tree, and a test passes a traversal in each.


## Closed

### B-80 — six recorded entries share one label, and only their age tells them apart

- **state:** closed (`ceecdeb5`) — change `fleet-recorded-session-peek`
- **reported:** 2026-08-26 by this session, LOOKING at the restore disclosure after
  `fleet-restore-last-composition` shipped
- **measured:** on the live record, one project's 49 entries include **six** rows reading
  `set-core-bugfix2` — `last seen 15.1h / 36.6h / 2.0d / 2.0d / 2.8d / 3.9d ago` — and a second
  label repeats five times. The cause is structural and correct: an entry is keyed on the session
  id and a `--resume` mints a new one, so one named agent accumulates one entry per resume.
- **why it matters, and which way it fails:** in the *unactionable* direction rather than the
  acting one — the list is honest, and nobody can choose from it. Two rows two days apart carrying
  the same name is exactly the state where a person picks the wrong conversation to resume, and
  the screen gave them no way to know. Deliberately left out of
  `fleet-restore-last-composition` (see its `design.md`, "Open Questions"): collapsing the
  duplicates changes what the RECORD means, which is a different act from fixing what restore
  offers.
- **closed with:** `groupByLabel()` renders a repeated label as **one lineage** stating how many
  conversations it holds and the newest one's age, opening to the individual entries — each still
  separately selectable, because an act that restored a lineage as a unit would start six
  conversations of one agent at once. And the discriminator the entries lacked now exists: a
  per-entry `what was this?` reads the last turns of that conversation from its own transcript
  through `GET /api/fleet/roster/{project}/{key}/peek` — nothing started, nothing resumed, nothing
  written down. Verified on the live record against a second instance: 47 flat rows became five
  lineages plus the singles, and a peek rendered `the last 6 turns of 92 — earlier ones are still
  in the transcript`. 18 new tests, all 18 failing without the source.
- **fixed when:** a repeated label renders as one lineage the reader can open — the resumes of one
  agent, newest first — or each row carries something besides its age that distinguishes it
  (first-seen, a transcript size, the last thing it was doing). Held by a test over a record with
  five same-label entries asserting the surface renders one group rather than five equal rows.

### B-78 — the restore offer is built from 30 days of HISTORY, so it promises back conversations nobody had open

- **state:** closed (`da98ddf7` core, `f6bc0166` surface, `a7f5ee6b` the height fix the look found) — change `fleet-restore-last-composition`
- **reported:** 2026-08-26 by the user, with a screenshot of the fleet screen: the header read
  `Restore 9 of 24 — 3 already running, 12 cannot be resumed`, and the ask was that restore
  offer *what is open now*, not everything.
- **measured:** the roster is an accumulating record — `RETENTION_SECONDS = 30 * 24 * 3600`
  (`lib/set_orch/fleet/roster.py:71`) — and `restore()` attempts **every** recorded entry for
  the project (`lib/set_orch/fleet/restore.py:161`, `for entry in entries`). Counted on this
  machine's own `fleet-roster.json`, comparing every entry against those seen in the LAST
  discovery round:

  ```
  projects: 18   recorded entries: 233   seen in the last round: 13
  worst single project: 109 recorded,  4 open
  the screenshotted one:  24 recorded,  3 open
  ```

  The duplication is not noise: one named agent accumulates one entry per `--resume`, because
  the key is the session id. In the screenshotted project a single label held **five** recorded
  session ids, of which one is the live conversation.
- **why it matters, and which way it fails:** in the direction that ACTS. The button's number is
  honest about what the code will do, and what the code will do is start nine sessions the user
  did not leave open — on a project where a mis-aimed click has already cost 21 started agents
  (`web/src/components/FleetRestore.tsx`, the `armed` note). "Everything ever recorded" and
  "the composition I had" are different sets, and only the second is what a restore means.
- **closed with:** the roster document now carries `last_round_at`, stamped by the write that
  stamps every entry that round saw, so "was open" is an exact equality rather than a time window;
  `read()` reports `in_last_round` per entry (`None`, never `False`, when the record cannot say);
  `restore()` takes an optional key selection where absent, empty and populated are three
  different requests. On the live record the same project now reads **24 recorded, 3 in the last
  round** — and on screen, `All 3 already running` instead of `Restore 9 of 24`. Verified in the
  browser, not only by test: 11 Python tests of which 10 fail without the source, 13 web tests all
  13 failing without it, and a baseline set diff (0 leaks) showing no new failure.
- **fixed when:** the offer's default set is the last observed COMPOSITION — the entries seen in
  the final discovery round before the fleet went down — with the recorded-but-not-open remainder
  reachable behind an expander, never silently dropped. Held by a test over a roster document
  whose entries carry three different `last_seen` rounds: the offer counts only the newest round,
  and the full list is still readable. A round with no entries must read as *"nothing was open
  when the fleet was last seen"*, not as the previous round's composition.

### B-29 — the terminal's last row is cut in half, and the last row is the status bar

- **state:** closed (see the verification at the end of this entry)
- **reported:** 2026-08-20 by the user, with a screenshot of the enlarged agent
  view — *"a terminal aljan a status rész szétesik"*.
- **measured:** a Playwright sweep of the viewport height against the live
  server, one framework-owned terminal open in the enlarged view. TWO
  independent mechanisms, both of which cut the LAST row and only the last row:

  | viewport | what the measurement says | last row visible |
  |---|---|---|
  | 520 px | `.xterm-screen` is **2 px taller than the host's client box** | 12 / 14 px |
  | 440 px | the card overflows the window by **19 px** | 4 / 14 px |
  | 400 px and below | overflows by 59–99 px | **0 / 14 px** |

  - **The 2 px** is the host's own border. `FitAddon` derives the row count from
    the outer box, so `border` (1 px top + 1 px bottom) is not subtracted: a
    224 px host has a 222 px client box, and 16 rows × 14 px = 224. At heights
    that land just under a row multiple it hands back one row more than fits.
  - **The overflow** is `min-h-[12rem]` on the terminal host meeting
    `overflow: hidden` on the enlarged card. Ancestor walk at 440 px:
    `[data-fleet-terminal]` `clientHeight 180` vs `scrollHeight 228`, inside
    `[data-fleet-enlarged]` `clientHeight 289` vs `scrollHeight 321`,
    `overflow: hidden/hidden`. The page itself cannot scroll to it —
    `document.scrollHeight == innerHeight` — so the rows are not merely below the
    fold, they are unreachable.

- **why it is not cosmetic:** a terminal program puts its status line on its last
  row. Cutting the last row is therefore not "losing a row", it is losing the one
  row that says what the agent is doing and what it is waiting for. And it fails
  in the reassuring direction: the terminal above it looks completely normal.

- **⚠ what a fix must NOT do:** it must not resolve the conflict by making the
  card scroll. That keeps the floor and puts the status bar below a fold the
  reader has to discover — the exact shape `ui-quality.md` forbids, *compaction
  must never hide a failure*. A short terminal is honest; a truncated one is not.
  The floor's own argument does not carry over from `MIN_COLS` either: a narrow
  terminal destroys a layout the program composed for N columns, while a short
  one only means fewer rows and a repaint.

- **fixed when:** at every viewport height in the sweep, the last rendered row is
  fully visible — its full cell height, inside both the host's client box and the
  window — and an e2e test asserts it by measuring rendered pixels, not by
  checking that a fit function ran.

- **fixed / verified 2026-08-20:** `web/tests/e2e/fleet-terminal-fits.spec.ts`,
  against the live server with a framework-owned agent this spec starts and stops
  itself. Two changes in `web/src/components/FleetTerminal.tsx`, and **each was
  mutation-tested separately, because either one alone leaves half the defect**:

  | | before | mutate the flex basis back | mutate the fit check out | both in place |
  |---|---|---|---|---|
  | 520 px | 12/14 px | 14/14 | **12/14 px** | 14/14 |
  | 440 px | 4/14 px | **4/14 px** | 14/14 | 14/14 |
  | 400 px | 0/14 px | **0/14 px** | 14/14 | 14/14 |

  - `refit()` now checks the RESULT of the fit — it measures the rendered
    `.xterm-screen` against the host's client box and drops a row when the fit
    handed back one more than fits. Measured against what was rendered rather
    than recomputed from the box: the cell height is xterm's, and a second copy
    of that arithmetic would be a second place to drift.
  - `flex-1 min-h-[12rem]` became `flex-[1_1_12rem] min-h-0`. The same 12 rem is
    now a *preference* rather than a floor: it still contributes 192 px to a
    content-sized grid card, and it yields in the enlarged card instead of
    pushing the terminal's bottom out of a `overflow: hidden` chain.

  The terminal gets short rather than truncated, which is the point — measured at
  the smallest height in the sweep it still renders 7 rows with the status line
  fully visible. The restore after each mutation was grep-verified, not assumed.

### B-7 — the layout control was overruled by whichever panels happened to be open
- **state:** closed (`038c39e3`)
- **reported:** 2026-08-19 by the user — *"column most itt a második rowt
  változtatta csak hogy hány oszlopot akarok jobb felső kapcsolónál és nem az
  összeset?"*, with a screenshot showing three stacked full-width tiles while 3
  columns was selected.
- **measured:** a tile with an open log or terminal carried `md:col-span-full`
  (`wide`), so with two of three tiles holding something open, choosing three
  columns re-laid out exactly one tile. The rule was there to stop ragged rows —
  obsolete once the rows became uniform.
- **fixed when / verified:** 1900×1100, three agents — choosing 3 gives 3 distinct
  column positions at 449 px each, choosing 2 gives 2 at 678 px.
- **reported together with:** the same message asked for the control to be drawn
  rather than numbered (*"oszlop 1,2,3,4 helyett ikonok kellenek amin látszik hogy
  hogy fog kinézni! layout ikonok"*). Done in the same commit — all four buttons
  render an SVG glyph and no digit, with the count kept in the label and in
  `data-fleet-columns`.

### B-0 — the right-hand panel left 59–73 % of the screen empty, and maximise stopped short of the bottom
- **state:** closed (`c4f4842f`)
- **reported:** 2026-08-19 by the user twice in their own words (*"nem használjuk
  ki a helyet jobb oldalt … azt akarom fixen legyen értelmes ablak mérete az
  agenteknek"*, *"agent maximize nem nyitja ki teljesen az aljáig az ablakot"*),
  and by this session earlier as a screen-review finding that was handed on and
  never done.
- **measured before:** 1900×1100 — content ended at 450 px in an 1100 px panel with
  five agents (59 % empty) and at 292 px with two (73 %); tile heights
  119/127/95/95/111.
- **measured after:** the grid spans 85→1088, `scrollHeight === clientHeight === 1003`
  (no gap), three tiles at 498 px each and equal; maximised card 85→1088 with the
  remaining 12 px being the panel's own padding.
- **the cause, for the next reader:** the panel was `overflow-y-auto`, so it had no
  height to give, and every tile sized itself from its own text while the terminal
  took a guessed `62vh`.

### B-129 — the usage strip renders an arbitrary 10px font size, breaking the design-drift gate on main
- **state:** open
- **reported:** 2026-08-30 by the board-strip session, running the design-drift suite
  while wiring the fleet board strip.
- **measured:** `cd web && npx vitest run tests/unit/designDrift.test.ts` —
  "carries no arbitrary font size" fails with exactly one hit:
  `components/FleetUsageStrip.tsx:113: <span className="text-[10px] text-fg-ghost shrink-0"`.
  Introduced by `15d06462` ("feat(usage): a short label before each compact usage bar
  pair"); the file is otherwise clean at HEAD. Pre-existing, not caused by the strip.
- **what proves it fixed:** the same vitest file passes; `git grep -n 'text-\[10px\]' web/src`
  returns nothing.
- **addendum, 2026-12-06 (fleet-usage-history-chart session):** still red, and the hit named
  above is stale. `FleetUsageStrip.tsx` is clean now; the same test in a detached worktree at
  HEAD `552972cb` fails with five hits in two other files: `components/FleetAutoAnswer.tsx:69`
  and `components/FleetWirePanel.tsx:155`, `:166`, `:345`, `:356` (all `text-[10px]`). The gate
  has been red on main for three months, so a new arbitrary font size anywhere lands unnoticed —
  the pass direction. The proof of a fix is unchanged.

### B-130 — the Fleet page suites flake under the in-flight agent-tree work, and the failing test MOVES between runs
- **state:** open
- **reported:** 2026-08-30 by the board-strip session while wiring the fleet board
  strip — it initially looked like the strip's fault, which is exactly why it is
  written down.
- **measured:** `cd web && npx vitest run tests/unit/fleetSurface.test.tsx
  tests/unit/fleetArrangement.test.tsx` run three times in minutes — different
  tests fail each time (task 7.4 enlarged-toggle, "drops the phase", "renders a
  waiting agent"), and the same failures occur with the strip **fully reverted**
  from `Fleet.tsx` (revert → run → re-apply, no stash). Isolated single-file runs
  also fail, so it is not parallel-file load. The working tree carries uncommitted
  `FleetProjectColumn.tsx` / `fleetTypes.ts` edits (the agent branch/worktree line)
  — the likely cause, still being written.
- **what proves it fixed:** those two files pass on three consecutive runs once the
  agent-tree work is committed; if they still flake then, the cause is elsewhere.

### B-131 — `tsc -b` fails on main: unused release-membership scaffolding in `FleetBoard.tsx`
- **state:** closed (fixed by wiring — the "wire them" branch of the report's own fork)
- **closed:** 2026-08-30; the release-selector work wired both symbols (`setReleaseChoice` drives the selector, `offBoardItems` renders the off-board group). Evidence: `cd web && npx tsc -b` exits with 0 lines of output at commit `306b1e5b`; the symbols are read in `FleetBoard.tsx` (selector + off-board group) and asserted by `fleetBoard.test.tsx` 30/30.
- **reported:** 2026-08-30 by the release-prep session while typechecking before a push.
- **measured:** `cd web && npx tsc -b` — two TS6133 errors at HEAD:
  `src/components/FleetBoard.tsx:480` (`setReleaseChoice` declared but never read) and
  `:486` (`offBoardItems` declared but never read). The file is untouched by the working
  tree at report time, so the errors are committed content. NOT verified against the
  parallel session's intent: the symbols look like the release-membership scaffolding that
  session is expected to wire next, so the fix may be "wire them", not "delete them".
- **note:** `tsc --noEmit` is blind here — only `tsc -b` measures (known property of this
  tree), which is why a fully-green commit sequence still carries this.
- **fixed when:** `npx tsc -b` on main exits clean, either by wiring or removing the two
  symbols, with the owning session's consent.

### B-132 — a dock/undock click before `loadDocks` resolves writes the stale list over the server
- **state:** open
- **reported:** 2026-08-30 by the misrender investigation (measured while probing, then reproduced by the probe itself).
- **measured:** `GET /api/fleet/layout` takes ~30-35 s (it runs discovery). Until it resolves, the page's dock list is the local default; any dock/undock click in that window calls `writeDocks` with the STALE list (`Fleet.tsx:2071-2075`, `loadDocks` lands late at `:2059`), silently deleting docked panels. During investigation the probe's click deleted the user's persisted files dock (`docks.consumer-app`). Same "late answer overwrites a click" class as `wiresTouched` (`Fleet.tsx:2019-2025`).
- **what proves it fixed:** a dock click issued while the layout request is still in flight survives the request's resolution — the clicked dock is still present in `docks` after `loadDocks` lands.

### B-133 — one session-drift agent crashes the whole wire endpoint: "no wire" meant "the view is dead"
- **state:** closed
- **reported:** 2026-08-30 by the user — "there is no wire right now" on the fleet screen; measured by this session.
- **measured:** `GET /api/fleet/channels` returned **HTTP 500** on every poll. Traceback (journalctl, set-web): `KeyError: '<session-uuid>'` at `fleet/channels.py` in `derive_channel_graph`'s rooms loop — `seat_by_session[str(node.session_id)]`. An agent joined through the unique-project-root fallback (session id absent from the roster, exactly one seat sharing its project root) gets `enrolled=True` with a session id that has NO roster entry, and the rooms loop keyed by session id — a guaranteed KeyError on exactly the case the fallback exists for. The 500 took down the wire payload for the whole fleet; the screen showed no wires at all. Found because the user asked for a LIVE test of the wire view (connect two agents) — the API was asked before any agents were connected.
- **fail direction:** silent and total — not a missing wire but a dead endpoint, dressed as an empty view.
- **fixed:** rooms loop resolves the seat by NAME (`node.seat`, set on both join paths) instead of by session id; regression test feeds a fallback-joined agent WITH a session id and asserts a real edge. Stash-and-rerun proven with the change's own new tests: the crash case reproduces on the old loop by construction (KeyError) and passes fixed; channels suite 24/24.
- **fixed when:** met — endpoint 200s with the fallback-joined agent live in the fleet.

### B-134 — a live session's own tile stays seat-less: sac's session suffix is not the harness session id, so the sanctioned join misses
- **state:** open
- **reported:** 2026-08-30 by this session, while wiring the fleet wire view live.
- **measured:** the fleet discovery lists this session (pid 2445628, harness session id `2854f26e-8abe-…`, tile `set-core-subproject-lines`) with `seat=null`; the bus roster holds the SAME session as `set-core#e832b7ce` (`sac whoami`: "writer: set-core#e832b7ce (this session)"; `sac agents --json` contains `e832b7ce`). The join in `fleet/channels.py` keys the roster by harness session id, so a seat whose suffix derives from something other than the harness uuid never joins — the tile reads "no seat on the messaging bus", its writes reach the bus (channel file created in `channels/wpc-board/`) but never light up its own node. Sibling sessions whose sac suffix DOES match their harness id (e.g. `set-core#547efd3b` ↔ node `547efd3b-09c8…`) join fine, which is why the drift is invisible most of the time.
- **fail direction:** false absence on the live view plus a misleading "no seat" instruction — the seat exists; the two identity systems disagree about the id.
- **fixed when:** a live session whose sac seat exists joins its own node regardless of which id each system derived, with a test feeding a roster whose session id differs from the discovery session id.

### B-135 — reported "fleet terminal copy-paste does not work, even with Shift" — the whole chain verifies green in headless Chromium, so the failure is environment-specific and not yet localised
- **state:** closed — narrowed 2026-09-01 to the Ctrl+Shift+C key, which the panel does not own and cannot own
- **reported:** 2026-09-01 by the user — *"copy-paste terminalbol megint nem mukodik. shift-tel sem"*, then "fleet copy paste nem mukodik".
- **measured (2026-09-01, headless Chromium via Playwright, against the LIVE dashboard on :7400, agent `set-core-1126`):** every step of the B-60…B-65 chain works — the mouse-taken marker shows; **Shift+drag selects** (green selection layer visible, 54 chars); **Ctrl+C with a selection announces "copied 54 chars" and the browser clipboard provably holds the selected text** (read back after a sentinel was planted); the Copy button with nothing selected correctly announces "not copied: nothing is selected"; **Ctrl+V and Ctrl+Shift+V both deliver the clipboard text into the agent's prompt** (verified on screen: four probe strings landed in the TUI input line, none prevented, target `xterm-helper-textarea`, focus correct after attach). Note: the first attach takes ~13 s on a cold page load (dynamic xterm chunks) — earlier "connecting…" readings were that, not a hang. Side effect of the probes, disclosed: the probe strings `AAA-paste-one` … `DDD-paste-four` sit in `set-core-1126`'s prompt buffer (never sent — no Enter).
- **measured again the same day, REAL Google Chrome (Playwright `channel: 'chrome'`, headed, the user's own X11 desktop, `XDG_SESSION_TYPE=x11` verified on gnome-shell):** clean A/B with no external clipboard writes in between — **Ctrl+C AND the panel Copy button both write the selected text into the X11 SYSTEM clipboard**, read back with `xclip -selection clipboard -o` (23 chars, matching the selection, for both paths; green notice both times). An earlier reading that seemed to show the button leaving the clipboard empty was the test's own `xclip` sentinel-plant racing (confound discarded — the planting demonstrably failed in the same run). End-to-end verdict: select → copy (both gestures) → system clipboard → paste all verify green in the user's browser class, on the user's machine, against the live server.
- **fail direction:** unknown until the user's exact step, browser and origin are named — the mechanism cannot be called broken from here; a report that contradicts a green measurement means the measurement covered the wrong environment, not that the report is wrong.
- **what would localise it:** (a) which step fails — select / copy / paste; (b) what the terminal's header row says after the attempt — green "copied N chars", amber "not copied: …", or nothing at all (the three outcomes point at three different layers); (c) browser and origin — answered 2026-09-01: Chrome, this machine, `localhost:7400`; (d) whether the tab predates the last `web/dist` rebuild — a stale tab is the B-77 shape (missing lazy chunks, silent failure) and is now the leading suspect, since the mechanism verifies green from a FRESH page; a hard refresh (Ctrl+Shift+R) is the discriminating step. Also live: `Ctrl+Shift+C` opens Chrome's DevTools and never reaches the page (B-63) — "even with shift" matches that key exactly; the copy key is plain `Ctrl+C` with a selection.
- **resolved:** the user confirmed the failing gesture the same day — *"ctrl-shuft- coundt work it opens the chrome debug"*. The copy key they were reaching for was `Ctrl+Shift+C`, which Chrome claims for DevTools before the page sees any keystroke; that is exactly the B-63 measurement, and it is why B-63 moved copy onto plain `Ctrl+C` with a selection. No panel change: every surface that teaches the key (the Copy button's accessible name, the tooltip) already says `Ctrl+C`; `isCopyRequest` still accepts `Ctrl+Shift+C` for browsers that do not claim it, and leaving that is deliberate.
- **closed when:** met — the report is narrowed to the key Chrome owns, and the mechanism was verified green twice in the user's own browser class on the live server.

### B-136 — the task 7.4 tab-strip tests in `fleetSurface.test.tsx` are flaky: the enlarge control is sometimes not in the DOM when the click fires
- **state:** open
- **reported:** 2026-09-05 by a peer session reading the full-suite results, then verified and narrowed by this session.
- **measured:** `npx vitest run tests/unit/fleetSurface.test.tsx -t "one tile enlarged"` fails on COMMITTED code, repeatedly, in both worlds: with the tab-strip/maximise change (`736d6182`) 1–2 of 3 tests fail per run; with `736d6182`'s Fleet.tsx swapped out for its predecessor (`HEAD~1`) 1–3 of 3 fail per run — so the flake predates that change and is not caused by it. Failure shape: `Unable to fire a "click" event - please provide a DOM element` at the `fireEvent.click(container.querySelector('[data-fleet-enlarged-toggle…]'))` line — the control is queried without a `waitFor` and is not there yet. In FULL-suite runs the same tests pass or fail run-to-run on identical code (measured across four runs), which is why the suite sometimes reports them green. The enlarged-tile click is also the pivot of the maximise work, so this flake keeps implicating whichever change last touched the strip.
- **fail direction:** intermittent red that reads as a regression by whoever touched the area last — and therefore risks training everybody to ignore the suite.
- **fixed when:** the click is waited on (`waitFor`/`findBy`, or the control's arrival asserted before firing), and the three tests pass in isolation N runs in a row (say 5) on committed code, in both the current head and its predecessor.

### B-137 — full-suite runs mask deterministic failures: tests that fail 3/3 in isolation pass in some full-suite runs
- **state:** open
- **reported:** 2026-09-05 by this session, while setting a failure baseline for the maximise work (the peer session's report prompted the isolation runs).
- **measured:** `tests/unit/fleetPanels.test.ts` "is exactly this list" (the KNOWN_PANEL_KINDS change-detector) failed 3/3 isolation runs while `PANEL_BOARD` was already committed (since 2026-08-30) — the detector was RED and the drift survived five days. In full-suite runs the same test failed once and PASSED in at least two later runs on identical code. `tests/unit/designDrift.test.ts` behaves the same: deterministic red in isolation (2/2), absent from some full-suite failure sets (run 4 of 2026-09-05: 3 failures, neither file among them). So a full-suite green is NOT evidence for these files; only isolation runs decide. Root cause NOT yet measured — candidate class is test-order/module-state pollution (FleetBoard's module-level `declaresCache` and localStorage-carrying fleet tests run in the same worker pool); entered as the measured behaviour, not the guessed cause.
- **fail direction:** the reassuring one — a deterministic, real defect reads as green depending on what ran before it.
- **fixed when:** a deterministic test's verdict is the same in isolation and in the full suite, demonstrated by running the fleet unit files in both orders and getting identical failure sets twice; then the detector tests get a scheduled isolation run so a committed drift cannot again survive on suite-order luck.
- **addendum, merged from a parallel session's register (measured 2026-09-01, same phenomenon, entered here so the evidence survives the merge):** three full `vitest run` executions (Node v24) of the SAME tree gave 5 failed / 1434 passed, then 9 failed / 1430 passed, then 6 failed / 1433 passed — and the extra failures (`fleetArrangement` "renders a waiting agent as waiting", `fleetSurface` "selects back"/"costs one click"/"keeps the phase", `srOnlyNotCopied`) all PASS when their file runs in isolation (e.g. `fleetArrangement` 23/23 alone), so the tests are not wrong about the code; the files pollute each other's state in the shared pool. The same session's earlier full run put three drift-guard files red on a clean tree (`designDrift.test.ts`, `fleetPanels.test.ts` known-list, `fleetSurface.test.tsx` tab-state guards), pre-existing the change under verification — the same masking class this entry measures.
- **environment note, same source:** `npx vitest` with the shell's default `/usr/bin/node` (v18.19.1) dies before running anything — `jsdom@29` → `html-encoding-sniffer@6` requires `@exodus/bytes` ESM, which only `require()`s on Node ≥ 22.12. The suite must run under the nvm Node (v24.15.0). Worth wiring into the test script so the next session does not re-derive this.

### B-138 — designDrift: five off-scale font sizes in `FleetUsageStrip.tsx` and `FleetWirePanel.tsx`
- **state:** open
- **reported:** 2026-09-05 by the peer session from a full-suite run; verified deterministic in isolation by this session (2/2 red) and confirmed pre-existing (fails on committed code untouched by that day's changes; neither file was modified by the maximise work).
- **measured:** `npx vitest run tests/unit/designDrift.test.ts` — "carries no arbitrary font size — the scale is 12/14/16" reports exactly 5 findings: `src/components/FleetUsageStrip.tsx:113` (`text-[10px]`), `src/components/FleetWirePanel.tsx:155` (`text-[10px]`), `:166`, `:345` (arbitrary-value classes), `:356` (`text-[10px]`). These are absolute sizes outside the declared 12/14/16 scale, so the smallest text on those two surfaces falls below the design system's floor and drifts from every other surface.
- **fixed when:** the findings list comes back empty (`expect(findings).toEqual([])` green in isolation), either by moving the sizes onto the scale or by a recorded, deliberate exception in the test — not by widening the assertion.

### B-139 — the fleet listing runs every project's status-contract subprocesses on a 30 s cycle even for projects with zero live agents: the refresh cost scales with the project roster, not the fleet
- **state:** open
- **reported:** 2026-09-05 by the user ("how optimised is the resource handling, watching only live agents — can the fleet / base refresh eat less"), then measured by this session.
- **measured:** `curl -w %{time_total}` against the live server (port 7400): `GET /api/fleet/agents` takes **2.3–13.8 s** per call while the client polls it every 5 s (`web/src/pages/Fleet.tsx:2204`), and `GET /api/fleet/channels` takes 1.2–3.8 s on the same 5 s cycle. In-process profiling splits the cost: `discover_agents` + `read_state` for the 7 live agents is **0.09 s** — the live-agent half is already cheap and correct. The dominant term is `_declared_stage_axis` (`lib/set_orch/api/fleet.py:378`), which resolves the status contract **for every project in the listing** (49 projects, only 2 of which publish contracts, and one of those has **zero live agents**) and runs each declared non-on-demand command — **24 subprocesses**, measured **25.9 s cold, ~26 s of toolchain work per 30 s TTL window** (`CACHE_TTL_SECONDS = 30`, `api/project_status.py:36`). With a 5 s poll that is ~85 % duty cycle of the consumers' contract commands, which is exactly the observed 2–14 s latency. Secondary: `discover_projects` returns 49 projects against 7 live agents, and 7 roots fail `git worktree list` with exit 128 on every listing (repeated stderr spam).
- **fail direction:** the expensive direction — a screen nobody is looking at (no live agent in most projects) still keeps two projects' full contract toolchains running back-to-back; the cost is paid per known project, not per watched agent, so it grows with the roster while the screen's promise is "live agents".
- **fixed when:** with a browser open on the fleet screen, `/api/fleet/agents` answers in well under 1 s at the p95 and the contract-subprocess duty cycle drops to a small fraction — specifically: contract queries for projects with no live agents are skipped or served from a much longer TTL, the per-call subprocess work stays bounded regardless of roster size, and the same curl measurement over several minutes shows sustained sub-second answers (not just a warm first call).
- **addendum, same day — deeper measurement CORRECTS the attribution above, and finds the mechanism worse:**
  - *Which project costs what.* Per-command timing in-process: the contract project with **zero live agents costs 0.9 s per full cycle** (9 commands, all sub-second). The project with **2 live agents costs 39.3 s per full cycle** (15 commands: `snapshot` 15.0 s, `release-readiness` 13.4 s, `intents` 5.0 s — those three are 86 % of it). So "gate on live agents" alone would fix almost nothing — the burn sits on the project the fleet IS watching.
  - *The ask is entirely wasted.* `declared_axis_from_results` was run on every one of that project's 15 answers: **no command declares a stage axis at all** — the listing's contract ask yields `declared=None`, every cycle, forever. `_declared_stage_axis` (`fleet.py:385`) queries ALL declared commands before the axis reader gets to see the first one, so an axis nobody declares still buys the full catalogue every 30 s.
  - *No single-flight.* `api/project_status.py:_cached_query` re-spawns on TTL expiry without checking whether the same query is already running. Observed on the live server: **4 concurrent `node … set-api.mjs snapshot` children** (2–15 s old) plus 3 `history` children, under the server pid. A query slower than the TTL re-spawns itself forever.
  - *Escalation, measured.* `/api/fleet/agents` grew from 2.3–13.8 s (morning) to **33.8–40.3 s per call** (evening) with the page open — each 5 s poll stacks another handler while earlier ones still run. Trivial endpoints inherit the contention: `/api/fleet/owner` is 0.00 s in-process yet 0.4–4.0 s over HTTP; load average 9.2; the server holds 1.8 GB RSS and had burned 25 h CPU in 12 h uptime (~2 cores continuous).
  - *Second-order pollers, attributed in-process:* `/api/fleet/roster` costs **2.83 s** (`roster.read` × 21 projects = 2.68 s) and `FleetProjectColumn.tsx:1005` refetches it on every answered `/api/fleet/agents` poll — i.e. attempts every 5 s; `/api/{project}/state` costs **0.93 s** (`_enrich_changes` 0.85 s of it) and `App.tsx:41` polls it every 5 s; `useSentinelData` polls 3 sentinel endpoints every **1 s**.
  - **Revised fixed-when:** the fleet listing's axis ask becomes lazy — query in declaration order, stop at the first declarer, and when none declares (the common case) do not re-ask the catalogue on every TTL, re-scan only rarely (config change or a long TTL). Plus single-flight per (project, command) — a running query must never be re-spawned; serve the previous answer until it lands — and a duration-aware TTL so a 15 s command is not re-asked on a 30 s cycle. Pass condition unchanged: sustained sub-second `/api/fleet/agents` with the page open, and the server's concurrent-contract-child count observed at ≤1 per (project, command).
- **outcome, same day — the three mechanisms SHIPPED and verified on the live server; the burn is gone, the sub-second pass condition is not yet met, so the entry stays open:**
  - *Shipped:* lazy axis ask with a 900 s absence re-walk window and a members gate (contract work now only for projects with live agents) — `lib/set_orch/api/fleet.py`; single-flight + duration-aware TTL (`_ttl_for`: cost × 10, floor 30 s, cap 600 s; failures keep the short window) — `lib/set_orch/api/project_status.py`; the roster read's 380 per-id transcript walks replaced by one index scan (`discovery.session_log_index`, selection-equivalent to `_session_log_for`, proven by a test that compares them on the same tree) — `lib/set_orch/fleet/roster.py` + `discovery.py`; the non-repo `git worktree list` warning demoted to debug. Suites: 184 passed, the one failure being pre-existing B-141.
  - *Verified on the live server, with a browser open on the fleet page:* concurrent contract children went from **4** to **0 observed over the whole measurement window**; the two 100 % CPU `bug-regression-gate` python processes are gone (they were the consumer project's own `snapshot` contract command running its fail-closed gate — spawned continuously by this endpoint's re-ask cycle, chain proven: `serve → set-api.mjs snapshot → check-bug-regression-tests.sh → python3`); **load average 9.2 → 1.8**; warm in-process endpoint cost 39 s → **0.32 s**; `roster.read` × 21 projects 2.68 s → **0.77 s**; contract subprocess duty cycle ~85 % → ~0 for this project (absence re-walk: once per 15 min).
  - *Not yet met:* `/api/fleet/agents` over HTTP still answers in ~1.5–7 s with the page open, against the sub-second pass condition. The in-process work is 0.32 s, so the adder is server-internal contention between the concurrent pollers whose per-call costs are still intrinsic — `_enrich_changes` 0.85 s, `roster.read` 0.77 s, the per-tile log reads — all on one GIL. That is the registered second-order list above; closing this entry waits on those being cheapened or de-polluted, not on the contract mechanism, which is proven.
  - *addendum, same night — the ~5 s adder narrowed to the sync threadpool, and the consumer project optimized its side:* `/api/fleet/owner` (0.00 s of work) answers bimodally 0.35 s / 3.7–4.4 s while `/docs` (async) answers in 0.5 ms — the stall lives in the sync route path. Thread states of the server with the page open: **all 40 AnyIO threadpool workers (pool capacity 40) in `hrtimer_nanosleep`** — requests queue behind sleepers. A py-spy profile of a freshly launched instance (ptrace workaround: py-spy launching the server as its own child, since ptrace_scope=1 blocks attaching) shows the same pool fully IDLE with no browser attached, and nothing pathological among the working samples — the sleeper state is produced by the browser's poll mix. The consumer project meanwhile cut its full contract cycle from 39.3 s to **14.0 s** (`snapshot` 15.0 → 3.3 s), so the once-per-15-min axis re-walk is now cheap too. Unresolved: which call the sleepers execute; the next measurement is a profile taken WHILE the page polls (py-spy launch + a headless browser driving the same endpoints), or simply an A/B with the tab closed.

### B-140 — `test_a_rename_carries_the_record_and_the_layout` expects a `carried` dict that has since gained `agent_order`; the change-detector was never updated
- **state:** open
- **reported:** 2026-09-06 by this session, while running the related suites for the B-139 perf fix.
- **measured:** `pytest tests/unit/test_fleet_api.py::test_a_rename_carries_the_record_and_the_layout` fails deterministically on committed code with no local change near it: `assert answer["carried"] == {"record": 1, "docked": 1, "splits": 1}` against an actual dict that also carries `'agent_order'` — added at `lib/set_orch/api/fleet.py:1494` (`carried["agent_order"] = fleet_layout.relabel_agent_order(...)`) when per-project agent ordering shipped; `grep agent_order tests/unit/test_fleet_api.py` finds nothing. Same defect class as B-137's known-panel list: the exact-list detector says less than the code carries, and the suite stays red until somebody reconciles the two.
- **fixed when:** the test's expected `carried` dict names `agent_order` (with its own carried fact asserted, not just counted) and the test passes 3/3 in isolation on committed code.

### B-141 — `test_a_recorded_origin_outranks_ancestry_and_says_which_it_is` builds a hand-rolled agent stand-in that `_cache_payload` has outgrown
- **state:** open
- **reported:** 2026-09-06 by this session, while running the discovery suite for the B-139 perf fix.
- **measured:** fails deterministically on committed HEAD with no local change near it (proof: the fix files stashed, the test still failed, stash restored): `AttributeError: '_A' object has no attribute 'session_log'` at `lib/set_orch/api/fleet.py:125` — `_cache_payload` now calls `read_cache_heat(agent.session_log)`, and the test's `_A` stand-in predates that field. The test docstring itself states the rule it now breaks: "A hand-listed stand-in is a second copy of `AgentState`, and this one drifted the moment the dataclass gained a field."
- **fixed when:** the stand-in is replaced by a real `AgentState` (or a complete minimal one) and the test passes 3/3 in isolation on committed code.

### B-142 — the push gate scans the NET diff of a range, so contamination sitting in an INTERMEDIATE commit's tree publishes unscanned when a whole branch goes out for the first time
- **state:** open
- **reported:** 2026-09-08 by this session, during the env-leak-gate propagation: the dry push scan of a sibling repo's 12 unpushed commits found the machine identity in a committed design doc, and working the case exposed the boundary.
- **measured:** range mode scans (a) whole files at HEAD (from the NET diff's file list) and (b) the net diff's added lines (`bin/set-leakscan`, range branch; `diff_added_lines` runs one `git diff <range>`). A line added in commit A and removed in commit C of the same range appears in NEITHER — yet `git push` of the range publishes commit A's full tree. Constructed on the actual case: the identity line sits in commit `0e16388`'s tree of the sibling's unpushed range AND at HEAD (so the existing checks block the push today); a forward-fix commit that removes the line from HEAD would make `set-leakscan --range "@{u}..HEAD"` exit 0 while the push still ships the line inside the intermediate commit's snapshot. Not published — the case was measured dry, nothing pushed.
- **fail direction:** publishes — and the gate reports clean while doing it, the exact shape the gate exists to refuse.
- **fixed when:** a first-publish range's scan covers intermediate trees — e.g. when the remote-side SHA is all zeros (first push of a ref), the env-marker/consumer-name content checks walk the range's per-commit added lines (`git log -p <base>..<head>` or per-commit `diff-tree`) instead of the net diff alone, a test holds the constructed case (leak added in A, removed in C, push refused), and the sibling-repo case itself is repaired before its next push.

### B-143 — discovery admits a harness tool child wearing the agent's exe+comm, and the roster seats it as an unnamed interactive agent
- **state:** CLOSED (2026-09-11, `e3647a5f`) — the entry stays; evidence below.
- **reported:** 2026-09-11 by the user, with a FleetView screenshot: the third docked panel rendered `unnamed · unknown cache · provider unrecorded` over `no input: this process has no session id, so no seat can be resolved`, and the user asked whether the panel is broken or it is "an agent without a terminal". Re-reported the same day with a second screenshot showing FIVE `unnamed ? ?` tabs in one project's tab strip — the one-tile-per-armed-Monitor direction this entry predicted — asking to hide them.
- **measured:** neither — the panel is truthful and the process is not an agent. `ps -p <pid>` showed a Monitor pipeline stage (`tail -n0 -F <consumer worktree log> | grep --line-buffered -E "<domain patterns>"`), no tty, no children, ancestry `claude → bash → bash → <pid>`, owned by a live named session busy in the same project. The process itself wears the borrowed identity: `/proc/<pid>/comm` = `claude` AND `/proc/<pid>/exe` = the agent binary, while `/proc/<pid>/cmdline` = the grep. So `discovery._live_agent_pids` (executable identity, `lib/set_orch/fleet/discovery.py:143`) matched it, `_kind_of` found none of `NON_INTERACTIVE_FLAGS` in a bare grep argv and defaulted it to `interactive`, and `roster.record` wrote `no-session:<project>/pid-<pid>` with `kind: "interactive"` into `~/.local/share/set-core/fleet-roster.json` — measured in the live file. Reproduced with current HEAD: `discover_agents()` returned 8 agents, 7 real sessions plus this one wearing tool argv; its parent line on the surface even resolves the true owner via `discovery.parent_seat` (`source: "ancestry"`).
- **fail direction:** a watcher reads as a chat. The docstring rejects argv-substring identity because shells wear words in paths; the missed case is argv and exe DISAGREEING, which is a child wearing a parent's identity, and no `-p`-class flag catches a bare `grep` stage. One wrong tile per armed Monitor per project, each with a dead input box offered into a pipe.
- **fixed when:** discovery treats a claude-identity process whose `argv[0]` is not the agent binary as NOT an agent (the argv/exe disagreement is the structural test, mirroring `_is_waiter_argv`), with a unit test holding the measured shape (comm=agent, exe=agent binary, argv[0]=a tool) — and the surface either drops such processes or shows them as watchers of their ancestry-resolved parent seat, never as unnamed chats.
- **CLOSED by `e3647a5f`:** `discovery._argv_belies_identity` refuses a candidate on the argv's positive testimony (`basename(argv[0]) != AGENT_COMM`), applied in `discover_agents` before the kind split; an unreadable argv excludes nothing, and the exclusion is NOT keyed on the missing record — a session at its start-up trust prompt has no record either. The roster self-heals: with the process no longer reported, `_retire_unseen_sessionless` drops the sessionless entry on the next full-sweep record. The new test fails on unfixed source (stash-and-rerun) and the two remaining failures in the touched suites are the registered B-141/B-126, failing identically with the fix stashed. The "show as a watcher of the parent seat" half was NOT built — hiding is what the user asked for; if a watcher view is wanted it is a new request, not this defect.

### B-144 — `set-project init --dry-run` is not dry: it registers the project and lets the external OpenSpec CLI write 25 files into the tree
- **state:** open
- **reported:** 2026-09-12 by this session, while diagnosing why a repo was missing from FleetView — the dry run was chosen precisely because the safety track advertises it as the honest preview
- **measured:** ran `set-project init --dry-run` in a previously unregistered sibling repo. Its own deploy honoured the flag (`Would deploy 20 command(s)`, `Would write version`, `Would register with manager at http://localhost:7400 (dry run — not sent)`), but two real writes happened anyway:
  1. **Registry.** `~/.config/set-core/projects.json` went from 47 to 48 entries, the new one carrying `addedAt: 2026-09-12T12:49:14Z`. The printed line `Project '<name>' registered` is past tense, not conditional — and `GET /api/fleet/agents` then returned 50 projects instead of 49, with the new one present at `sources: ["registry"]`.
  2. **The tree.** `git status --porcelain` in that repo went from clean to `?? .claude/` + `?? openspec/`. `find .claude openspec -type f` = 26 files, of which exactly one (`.claude/settings.json`, dated 2026-08-19) predates the run: **25 files written** — `.claude/commands/opsx/*.md` (12), `.claude/skills/openspec-*/SKILL.md` (12) and `openspec/config.yaml`. The dry-run output itself prints the external tool's real completion banner (`OpenSpec structure created`, `Setup complete for Claude Code`, `Initialized OpenSpec`), so the writes are the **external `openspec init` call**, which never learns about the flag — the framework's own guarded write paths all held.
- **fail direction:** the worst available for this particular command. `--dry-run` is the one step the deploy-safety rule tells every session to run FIRST against a consumer tree, and the guarantee it is trusted for ("proven not to write in preview", verified by a 2477-file sha256 snapshot) is true only of the paths the framework itself owns. The snapshot that established it was taken on a tree where OpenSpec was already initialised, so the one call that writes had nothing left to create and the measurement came back zero — a preview is destructive exactly and only on a tree that has never been initialised, which is every first look at a new project.
- **earlier sighting, folded in on merge (2026-09-21):** first measured 2026-08-31 on a second machine, while registering a freshly cloned consumer repo: `set-project init --dry-run` printed `Project '<name>' registered` and `~/.config/set-core/projects.json` gained the entry in the same second — file mtime `Aug 31 12:45:24`, entry `addedAt: 2026-08-31T10:45:24Z`, both equal to the dry-run's run time; a read of the same file minutes earlier had no such entry (full key list, not a truncated read). Only the registry write was seen then — that tree already had OpenSpec initialised, so the 25-file write below had nothing to create, which is the blind spot this entry names. That sighting was registered as **B-143** in commit `81106898` before the two machines' registers met; the number here is the published one.
- **third sighting (2026-10-07, at 1af3cbcf):** a dry run in a freshly `git init`-ed EMPTY directory again wrote the registry entry (`addedAt: 2026-10-07T12:44:10Z`, the dry run's own second) and printed `Project '<name>' registered`; the tree gained only an empty `.claude/` directory, with no `openspec/`, so the external-CLI write path did not fire on this tree — the registry write is the half that reproduces every time.
- **also:** the guard reasoning generalises past this call — a preview that shells out to any tool inherits that tool's writes, and the flag stops at the process boundary unless something carries it.
- **fixed when:** `set-project init --dry-run` performs **zero** writes on a never-initialised tree — the OpenSpec init step is skipped (and printed as `Would initialize OpenSpec`) and the registry entry is not made (printed as `Would register project '<name>'`) — proven by a test that runs the dry run against a fresh git repo fixture and asserts (a) `git status --porcelain` is empty and no new untracked paths exist, (b) the registry file's byte content is unchanged. Stash-and-rerun must show the test red on the unfixed source.

### B-145 — the dashboard's module script is sometimes never requested on load in an automation-driven Chrome tab, leaving `#root` empty with no error
- **state:** open — not yet shown to be a product defect
- **reported:** 2026-09-21 by this session, while looking at the fleet screen for `fleet-restore-across-projects`
- **measured:** three fresh navigations to `http://localhost:7400/` in a Claude-in-Chrome tab (`document.visibilityState === "hidden"`) left `#root` with 0 children after 8 s; `document.readyState` stayed `interactive`; `performance.getEntriesByType('resource')` listed the CSS asset (200) but **no request for the `index-*.js` module at all**; the console held no error. A manual `await import('/assets/index-<hash>.js')` rendered the screen at once. One navigation in the same tab rendered normally.
- **fail direction:** a blank page with no error, so it reads as "the dashboard is down" rather than as a load that never started.
- **open question, and it decides whether this is ours:** whether a visible, human-driven tab ever shows it. Nothing measured so far rules out the browser deferring module loads in a hidden automation tab.
- **fixed when:** either a visible tab is shown to reproduce it and the cause is fixed with a check that `#root` is populated after a cold load, or it is shown to happen only in hidden tabs and this entry is closed as not a product defect, with that measurement.

### B-149 — the web unit suite is flaky: 8 of 9 failures come and go on identical source, so any regression set-diff against it lies in both directions
- **state:** open
- **reported:** 2026-09-21 by this session, while taking a baseline for `fleet-structured-notices` — noticed only because the first set-diff claimed the change had *fixed* four unrelated fleet tests, which it cannot have done. A result that flatters the change is the one to distrust.
- **measured:** four runs of `npm run test:unit` (node 24; node 18 dies with `ERR_REQUIRE_ESM`) over **identical** source — one before any edit, three after — gave **7, 3, 5 and 5** failures. Union across the four runs: **9 distinct tests**. Failing in *every* run: **1** (`tests/unit/designDrift.test.ts :: design-system drift carries no arbitrary font size — the scale is 12/14/16`). So 8 of 9 are non-deterministic. Two consecutive runs of the same code differed on four tests: `fleetArrangement.test.tsx :: renders a waiting agent as waiting, not as quiet`, `fleetSurface.test.tsx :: drops the phase where the header is already shouting it`, and two of `fleetSurface.test.tsx :: task 7.4 …`. Sets captured at `scratchpad/baseline/web-unit-flaky-union.txt` and `…/web-unit-stable-fails.txt`.
- **fail direction:** both, which is what makes it expensive. A change is credited with fixes it did not make, and — the costly half — a real regression it *did* cause sits inside the flaky set and reads as "pre-existing debt, ignore it". The repository's own regression discipline is a set diff against a baseline, and a flaky baseline silently degrades every such check made after it, in every change, without anything reporting that it has.
- **note:** this is the same class the project rules already name — *a debt figure is a measurement with a timestamp* — one level worse, because here the figure is not even stable within one commit. The count cannot be quoted at all; only a union across several runs is usable, and then only to say a failure is *not* new.
- **fixed when:** ten consecutive runs of the unaffected suite produce an identical failing set, and the cause of the non-determinism is named (shared module state across files, a real timer, an unawaited effect, or test-order dependence — `vitest run --sequence.shuffle` and per-file isolation will separate those). Until then, any change using a set diff must build its baseline from a union of at least three runs and say so.

### B-150 — an always-red test absorbs new violations invisibly: the drift check hid three this change had just added
- **state:** open — the masking half is unfixed; the three violations it hid are fixed
- **reported:** 2026-09-23 by this session, while finishing `fleet-structured-notices`. Found only because a *deterministic* failure looked wrong among a flaky union and was re-run on its own instead of being waved through as known debt.
- **measured:** `tests/unit/designDrift.test.ts :: carries no arbitrary font size — the scale is 12/14/16` failed in **3 of 3** runs (B-146 already names it as the one stable failure). Its assertion is `expect(hits(/text-\[\d+px\]/)).toEqual([])` — a set, not a boolean. The set held **7** entries: `FleetWirePanel.tsx` ×4, which `git show HEAD:` confirms were already there, and **3 that were not** — `FleetRestore.tsx:191,202` (0 at HEAD, 2 added by this change) and `Panel.tsx:144` (a new, untracked file). So a change added three violations to a rule, and every regression check passed them: the test's NAME was already on the known-failing list, so a name-level set diff reported "no failure outside the known set" — which was true, and useless.
- **fail direction:** silent accumulation, in the direction that feels safe. An always-red test is a place new violations can be parked forever, and the longer it stays red the more it absorbs. It also makes the debt look static (`4 hits`) while it grows, so nobody sees a reason to act. This is the project's own *"a completeness claim is a measurement, not a summary"* one layer down: the summary here is the test's pass/fail bit, and the measurement is its hit set.
- **also:** the same shape applies to every assertion whose value is a collection — a red `toEqual([])` on a growing list is indistinguishable from a red one on a static list, from the outside.
- **fixed when:** two things, and the second is the one that generalises.
  1. `FleetWirePanel.tsx`'s four `text-[10px]` uses are on the 12/14/16 scale (or the file is explicitly allowlisted in `designDrift.test.ts` with the reason written there), so the test is green and can fail meaningfully again.
  2. A regression check compares an already-failing test's **hit set** against its baseline hit set, not its name — proven by a test that adds one violation to a file while the check is red and asserts the check reports it. Until then, any change touching a file named in a red collection assertion must diff that assertion's own output before and after, and say so.

### B-151 — a consumer's name is in the tracked tree and in a commit message of this PUBLIC repo, and the pre-push gate cannot see it because it scans the range, not the tree
- **state:** open — needs the user's decision; nothing has been scrubbed
- **reported:** 2026-09-23 by this session, running a confidentiality check after archiving an unrelated change. Not found by any gate that ran during that work.
- **measured:** `set-leakscan --tree` over 5603 tracked files returns **3 blocking findings**, all pre-existing and all already pushed: a consumer slug in `openspec/changes/fleet-pm-mode/tasks.md:86` (with several sentences of that consumer's own Hungarian text quoted around it), the same slug in `tests/unit/test_fleet_state.py:420`, and one in the message of commit `5930a07ae275`. A word-boundary `grep` finds **two more the scanner does NOT flag** — `lib/set_orch/usage/accounts.py:9` and `web/tests/unit/fleetUsageBars.test.ts:344` — because both use the bare stem where the registry holds the fuller slug. So the tree carries at least five references and the scanner sees three of them.
- **fail direction:** the worst one for a confidentiality control — quiet, and in the direction of looking safe. Three separate gates passed this work (`pre-commit`, the agent `PreToolUse` hook, and a pre-push `set-leakscan` on the unpushed range, reported `clean (45 files)`), because every one of them scans **what a change ADDS**. That is deliberate and correct for a commit gate, and it means the tree-wide state is checked by nothing on the path a person actually walks. The release-safety rule already names this as check 6 — *the whole tracked tree, not just the diff* — and it is the one check with no command wired into any hook.
- **second, narrower defect:** the name list resolves from the registry's slugs, so a reference to the distinctive **stem** of a consumer's name does not match. A pattern that only catches the full slug will keep missing the form people actually write in prose.
- **already pushed, so state plainly what that means:** this is not revocable by scrubbing. The repository is public and the commits are on `github/main`; a history rewrite is cleanup, not remediation, and it would break every sha reference in this register and in the archived changes. Whether to rewrite is the user's call, not an agent's.
- **CORRECTION 2026-09-23, an hour after this entry was written — the fix below was ordered wrong, and measuring it reversed the priority.** The entry led with a tree gate on pre-push and buried the stem gap third. Measured: `set-leakscan --message` on a consumer name written as a bare stem in prose returns **clean**, while the same name written as its full registered slug is refused — so the bare stem passes the commit gate, the push gate and the agent hook alike. That is the only one of the three items that prevents a FUTURE leak; the other two are cleanup of a name already published and irreversible. And wiring `--tree` into pre-push while it exits 1 would block the next push outright, at **8.45 s** per run, whose first consequence is somebody reaching for `--no-verify` — the outcome this repo's own rule calls worse than having no gate. It would also be an always-red check, which is B-150 in this same register.
- **SECOND DEFECT, found 2026-09-23 by tripping it — the gate table in `release-safety.md` describes three gates, and TWO OF THEM DO NOT EXIST in this checkout.** Measured: `ls .git/hooks/` contains **only `.sample` files**, and `git config core.hooksPath` is unset. So `pre-commit`, `commit-msg` and `pre-push` are all absent — a human committing or pushing here passes no leak gate whatsoever, while the rule's table reads as though three actors are covered. The hooks ship behind `set-leakscan --install-hooks`, which nobody ran in this clone, and nothing anywhere reports that they are missing.
- **THIRD DEFECT, same session, same cause as the miss above: the surviving agent gate is disarmed by chaining.** `set-hook-leakscan` is a `PreToolUse` hook, so it runs **before** the bash command it guards. Its commit gate is `set-leakscan --staged`. Write the commit as `git add X && git commit X` in ONE invocation and the scan runs against the index **as it was before the add** — honestly clean, about nothing. The `push` half fails identically: its scan reads the unpushed range, and the offending commit is created later in the same chain. This is not a scanner bug and no pattern change fixes it; it is a timing property of a pre-execution hook, and it is why an earlier commit in this same session WAS blocked correctly — there the `git add` had run as its own command, so the index was populated when the hook fired.
- **How it was found, which is the only reason it is in writing:** by committing a consumer's registered slug into THIS FILE, in the entry about consumer names reaching public files, and pushing it. Three gates reported clean: the agent hook (empty index), the range scan (commit not yet made), and the git hooks (not installed). The tree scan named it immediately afterwards. Every failure was in the direction of looking clean.
- **re-measured 2026-11-23** (`fleet-era-consolidation` 6.1): `set-leakscan --tree` → 3 consumer-name and 90 deny-term findings in the tree, 1 + 22 in commit messages; the deny-term ones are mostly a private repository's name in prose (`CLAUDE.md`, research notes, archived changes). Still a user decision; the inventory in that change's design.md (D8) points here instead of scrubbing.
- **fixed when:** the stem item is the one that pays; the other two are optional cleanup, in this order.
  1. **(the valuable one)** The name list also matches the distinctive stem of each registered slug, so a reference written in prose is caught at commit time by the gates that already run. Hold the measured miss in a test, using a fixture slug rather than a real one: the stem written in prose must fire, and a word that merely contains it as a substring (`splitlines` contains the stem of one registered slug) must not — the trap this entry was found through.
  2. If tree coverage is wanted, `set-leakscan --tree` belongs in **CI on `main`**, not on pre-push: 8.45 s taxes nobody there, and a red result is visible without blocking a person mid-push. It must not be wired anywhere blocking until the findings below are zero, or it is a gate whose only use is to be bypassed.
  3. `set-leakscan --install-hooks` has actually been run in this clone, verified by `ls .git/hooks/`, and something reports when the hooks are missing rather than leaving their absence silent. A gate that is documented and not installed is worse than one that is neither, because the document is what people trust.
  4. The agent hook stops trusting a pre-execution scan of post-execution state: either it refuses a command that stages and commits in one invocation, or it scans the working tree the command will commit rather than the index it has not written yet. A test must hold the chained shape, because the unchained one already passes.
  5. The five known references are generalised to neutral names per the confidentiality rule, in a change of their own, and `--tree` comes back clean.
### B-152 — every file-panel read re-runs full agent discovery just to confirm the root is known
- **renumbered:** B-146 → B-152 in the 2026-09-24 merge with origin; the other machine had already published B-146. Commit messages written before the merge cite B-146.
- **state:** OPEN — narrowed 2026-09-21: the transcript glob is gone (`discover_agents` now builds `session_log_index()` once). `_known_root` measured 55–62 ms over 5 warm calls, down from ~340 ms, so the 50 ms bar below is NOT yet met; what is left is discovery's per-agent git subprocesses, still paid on every read.
- **reported:** 2026-09-21 by this session, while measuring a user report that the file panel loads slowly
- **measured:** `/api/fleet/files/content`, `/files/raw` and `/files` all start with `_known_root` (`lib/set_orch/api/files.py:117`) → `_start_location_verdict` → `_known_roots()` (`lib/set_orch/api/fleet.py:1015`) → `discover_agents(include_oneshot=True)`. cProfile of one `_known_root` call: 0.34 s, of which 0.30 s is `_session_log_for` globbing `~/.claude/projects/*/<id>.jsonl` once per agent — 64 330 `lstat`s over 6 433 transcript directories for 10 agents. Warm, a 5 KB file read is 0.27–0.87 s end to end. `session_log_index()` (B-139) already exists as the one-scan alternative and is not used on this path.
- **fail direction:** slowness only — the guard's verdict is correct; the cost scales with the transcript-directory count, not with the request.
- **fixed when:** one file read costs one discovery-free (or one-scan) root check — measured as `_known_root` under 50 ms on a machine with ≥6 000 transcript dirs — with the verdict unchanged for a worktree of a known project and for an unknown directory (both already covered by the `_known_root` tests).
### B-157 — two `desktop-open` contract behaviours are in the code and in NO spec: the local-page refusal class, and the request field that lifts it
- **renumbered:** B-153 → B-157 in the 2026-10-03 merge with origin. B-153 was already published (the docked-panel entry, closed 2026-09-23) and I missed it: I picked the next number from `grep '^### B-' | tail -8`, which shows the file's TAIL, while the closed entries sit near the TOP. The tail is not the maximum. Commit messages `e916265f` and `827d242d` cite B-153, and so does `openspec/changes/archive/2026-09-28-desktop-open-local-page-contract/` in its proposal and design — those are history and stay as written, the same way the file already leaves pre-merge commit messages citing their old numbers. This line is the pointer in the direction a reader actually travels.
- **state:** CLOSED 2026-09-28 by `2026-09-28-desktop-open-local-page-contract` — two requirements now in `openspec/specs/desktop-open/spec.md`: the local-page class, and the field that lifts it with the boundary stated in both directions. The entry's own proof holds: the two greps below, which returned nothing, now return the requirement.
- **and writing it found the gap IN the class, which is the reason this entry was worth the file.** `.svg`/`.svgz` were excluded from the class explicitly, on the stated grounds that an image must keep opening and that nobody had measured them. Sweeping this machine's association table measured them: every other handed-over suffix resolves to Preview, VLC, Pages, Xcode or TextEdit — `.svg` and `.svgz` resolve to the **browser**. Both are in the class now. Note what did the finding: not a review of the code, which had been read twice that day, but the act of writing down what the class IS. A spec for shipped behaviour is usually argued for as a record; here it worked as an instrument.
- **reported:** 2026-09-28 by this session, while archiving `desktop-open-macos` — the merged `openspec/specs/desktop-open/spec.md` was read end to end to confirm the new deltas landed, and two shipped behaviours were absent from it.
- **measured:** `grep -rn 'viewed\|allow_pages\|local page\|html' openspec/specs/desktop-open/spec.md` returns **nothing**, and `grep -rl 'ASSOCIATION_INTERPRETS\|opens as a local page' openspec/` returns **nothing anywhere under `openspec/`** — not a change, not an archive. The two behaviours and the commits that shipped them:
  - `_ASSOCIATION_INTERPRETS = (".html", ".htm", ".xhtml", ".xht", ".shtml", ".mhtml")` — a refusal class of its own, distinct from "the desktop RUNS it": a local page is *interpreted*, and can read this machine's files. Shipped in `38a534c6` as part of a measured defect fix (`B-89`).
  - `OpenRequest.viewed` / `refusal(allow_pages=...)` — a **new request-body field** that LIFTS that refusal. Shipped in `55b961c2` on 2026-09-25.
  The merged spec's seven requirements are: one path can be handed over, what must never be handed over, reads nothing and persists nothing, a refusal is an answer, the opener is the host platform's, a `.app` is a launcher. None of them mentions either behaviour, and the second one changes the request body while the last change's own proposal says "no API shape change: same route, same request body" — true when written, stale now.
- **fail direction:** **documentation only, verified rather than assumed.** The narrower statement is the actionable one: the code is right. Checked 2026-09-28 — `refusal()` runs the launcher and association-runs lists BEFORE the `allow_pages` branch (`lib/set_orch/api/desktop.py:198-224`), so nothing that RUNS becomes reachable with the flag set, and the executable-bit check still follows it; and the only two callers are `web/src/components/FleetFileView.tsx:466`, which sends `viewed` solely from the toolbar button on an already-open file, and `web/src/components/FleetTerminal.tsx:948`, which does not send it at all. So the risk is not an open door — it is that the next reader widening this guard has a spec listing six refusal classes when the code has seven, and no requirement anywhere stating why a field may lift one of them or what must stay refused when it does. That is exactly the reading a spec exists to prevent.
- **the code claim is now a LIVE measurement, not a code read.** Added the same day, because the two are not the same evidence and the entry rested on the weaker one. Against `set-web` restarted at 2026-09-28 01:19:53 on the merged code (the process before it had started 3 days earlier and answered the `viewed` probe with a refusal, which is how the staleness was noticed): `.html` + `viewed: true` → `{"opened": true}`; the same `.html` with no flag → refused as a local page; `/System/Applications/Preview.app` + `viewed: true` → **refused**, `a .app bundle is a launcher, not a document`; a `.dmg` + `viewed: true` → **refused**, `a .dmg file is RUN by whatever the desktop associates with it`. So the flag lifts exactly one class on the running system, which is what the missing requirement should say.
- **fixed when:** one retroactive change — tasks already done, then archived so the deltas reach `openspec/specs/` — carries both, following `2026-07-24-consumer-status-contract` as the worked example. It must state (a) the interprets class as its own requirement, with the reason it is not the RUN class, (b) that a caller-supplied field may lift *that* class and nothing else, with the scenario that a `.app`, a `.dmg` and an executable stay refused with `viewed: true` — the assertion the existing test already makes, so the spec and the test agree rather than each standing alone, and (c) that the server cannot verify the flag, which the code comment says and no requirement does. Proof it is fixed: the two greps above return the requirement instead of nothing.
### B-158 — `peek`, `inbox` and `rooms` report a DEAD relay exactly as they report a quiet one: `(no new messages)`
- **renumbered:** B-154 → B-158 in the 2026-10-03 merge with origin, same cause as B-157 above — B-154 was already published (the stale-listing entry, closed 2026-09-24). Commit message `25aa121a` cites B-154.
- **state:** OPEN — the fix belongs in `set-agent-comm`, not in this repo; it is registered here because the surface that goes blind is this project's cross-project channel, and because a session polling for peer mail is the thing that gets misled.
- **reported:** 2026-09-30 by this session, while polling the `set-core` room during an unattended watch loop.
- **measured, and the outage is real rather than a blip.** The watcher fired `relay "set-core" unreachable (relay 404)`. Probing the relay host: **every** path — `/`, `/health`, `/healthz`, `/api`, `/rooms`, `/rooms/set-core` — returns `404` with `x-railway-fallback: true` and the body `{"status":"error","code":404,"message":"Application not found"}`. That header and that message are the platform's edge answering for a domain with **no application behind it**, so the service is undeployed or deleted, not crashed mid-request and not a DNS failure. (A *different* failure 26 hours earlier, `fetch failed`, WAS transient: the host resolved and answered 200 minutes later. Two unlike causes wearing one word, "unreachable", is part of why this entry names the body and the header rather than the symptom.)
- **and here is the defect, which is not the outage.** With the relay in that state, all three read surfaces answer as if the room were merely quiet:
  - `sac peek set-core` → `(no new messages)`
  - `sac inbox set-core` → `(no new messages)`
  - `sac rooms` → prints the room, the relay URL and `← you are in this one`, with **no marker of any kind**; grepping its output for `unreach|error|offline|down|404` returns nothing.
  Only `sac wait` reports it, and only as a transient event that scrolls past. A session that checks mail by polling — which is the documented resume procedure after a compact — sees the same three words whether the peer said nothing or the transport is gone.
- **fail direction: silence reads as calm, which is the one direction that costs a decision.** A dead relay and an idle peer are indistinguishable at the surface, so the longer the outage runs the more confident the wrong reading becomes: "they have not answered yet" instead of "they cannot". This is the same shape as a gap reported as a zero, and this project has already paid for it once in the other direction — a working system read as dead because a different transport's number was quoted for it.
- **fixed when:** a read surface states the transport's condition rather than omitting it. Minimally: `peek` and `inbox` print `(no new messages — relay unreachable since <t>)` when the last relay contact failed, and `rooms` marks the affected relay rooms. The entry is closed by taking the relay down and checking that all three say so — the check is cheap and is the only one that proves the fix, because a reachable relay produces the correct output either way.

### B-172 — `set-kb` splits a hyphenated document number into loose tokens, so a query naming one exact number cannot find the document that carries it
- **state:** open (engine fix and synthetic corpus test landed 2026-12-26; external office archive eval top-3 re-measurement still pending). `lib/set_kb/search.py:to_match()` now extracts digit-bearing `-`/`/`-joined identifiers (`COMPOUND_CODE_RE`, splitting slash-joined code pairs like `B-179/B-172` and trimming trailing non-digit suffixes like Hungarian `-as`/`-ös`) into exact FTS5 adjacent-token phrases (`"rv 2025 0683"`, `"x 2025 0683"`) without emitting their loose segments as separate OR terms, preserving 1-character prefixes (`X`) and leaving prose hyphenated words without digits untouched. Measured: `test_b172_hyphenated_document_number_ranks_exact_document_first` and the `test_kb_*.py` suite (including `test_kb_oracle.py`) passed on the heavy-run host.
- **reported:** 2026-11-12 by this session, while measuring `kb-hungarian-stemming` on a Hungarian office archive (14k documents converted to Markdown, 15 clerk prompts with ground truth).
- **measured:** the prompt *"Hol találom ennek a rendelésnek a szállítólevelét: RV-2025-0683?"* misses its target in the top 10 with every language arm. `TOKEN_RE` (`[^\W_]{2,}`, `lib/set_kb/search.py`) turns `RV-2025-0683` into `rv`, `2025` and `0683`, and `to_match` ORs them as separate terms. The top hits were the delivery note and the invoice whose OWN numbers end in `0683` (`SZL-2025-0683`, `PRV-2025-0683`). The document that actually names order `RV-2025-0683` scored below them: matching the shared `2025` and `0683` outranks matching the identifier.
- **fail direction:** a wrong document ranked first with a confident snippet, which is worse than a miss. Office prose is full of these numbers (invoice, order and delivery-note numbers), and they are what a clerk searches by.
- **direction for the fix, not yet measured:** send a token run joined by `-` or `/` in the query as an FTS5 phrase (`"rv 2025 0683"`, adjacent tokens). A sibling plugin on the same upstream engine passes document numbers through whole and links them; adopt its shape after reading it.
- **fixed when:** a test corpus holds `X-2025-0683` in one document and `Y-2025-0683` plus `X-2025-0673` in others, and the query `X-2025-0683` ranks the first document #1. The office eval's order-number prompt moves into the top 3.

### B-179 — the agent-side leak gate never scans a commit message given as `-F -` with a heredoc
- **state:** closed (2026-12-26). `bin/set-hook-leakscan` now parses command lines and attached heredoc bodies together (`_split_heredocs`, excluding `<<<` from `HEREDOC_START`, merging backslash line continuations via `_join_continuations`), handles `-F -` / `-F-` / `-aF -` / `--file=-` inside `git commit` segments with same-pipeline heredocs (`git commit -F - <<'MSG'`, `cat <<'MSG' | git commit -F -`, and backslash-continued commits) and single/quoted/multiline here-strings (`<<<`, with quote-aware pipeline splitting), scans them with `set-leakscan --message`, and prints an explicit stderr warning (`not scanned`) when `-F -` has no readable heredoc or contains unexpanded shell syntax/unterminated quotes. Measured: `test_b179_commit_dash_F_dash_heredoc_is_scanned_and_missing_heredoc_warns` and `test_leakscan*.py` passed on the heavy-run host.
- **reported:** 2026-11-13 by this session, while fixing the gate's target resolution (change `leakscan-hook-target-resolution`).
- **measured:** `strip_heredocs` removes heredoc bodies before the verb is matched, which is right for a file being WRITTEN. But `git commit -F - <<'MSG' … MSG` passes the message on stdin, and `extract_commit_message` reads `-F -` as a file named `-` relative to the target, which does not exist, so `OSError` is swallowed. The message is not scanned at all, and nothing says so. Agents in the downstream family commit this way routinely (both measured false refusals used it). Measured on a scratch repository with a test registry: the same consumer name gets exit 2 in `-m "…"` and exit 0 in `-F - <<'MSG' … MSG`.
- **fail direction:** pass. A message carrying a consumer name or an env-marker goes through the PreToolUse gate unscanned. The git `commit-msg` hook still catches it where it is installed, and an agent is bound by that hook only while it does not bypass it, which is the case this gate exists for.
- **fixed when:** a hook test commits with `-F - <<'MSG'` whose body carries the test consumer name and gets exit 2. The same command with a clean body gets exit 0, and a `-F -` with no readable heredoc says on stderr that the message was not scanned.

### B-183 — a multi-select question answered on the channel without the ✅ close collects in silence: no receipt, no answer, and the user reads the silence as the relay being broken
- **state:** OPEN, fix landed in the bridge — the bridge repository carries the one-time receipt (its commit `9df6456`, self-test 141/141, its own item `SYS-1346` names the pending live measurement); this entry closes when a real multi-select question answered without the ✅ produces exactly one receipt on the channel. Registered here because the surface that went blind is this framework's question relay, and the bridge's silence is what made the user switch the whole relay off.
- **reported:** 2026-11-19 by the user by dictation, after the afternoon's relay traffic: *"nem játszotta át azt az üzenetet … minden terminál blokkoló üzenetnek át kell jönnie"*.
- **measured:** `~/.local/share/set-core/question-relay/relay.log` — three sessions' questions (one each from two projects), each asked twice: the first incarnation timed out at 3300 s and released to its terminal (16:23–16:25 local), the re-asked second was handed over 15:25–16:35 local and was released at 16:42 by the switch being turned off, not by a timeout; the bridge log (`wpc-kerdes.log` in the bridge repository's own state dir) shows every post DID reach Discord, and the user answering OTHER posts in the same channel minutes later. For the one multi-select question (`tobb: true`, session `223e4e11`) the bridge logged **`gyűlik, de a ✅ hiányzik`** twice (15:35:56, 15:39:20 UTC) — his option reactions collected, the ✅ close never arrived, and **no answer was ever written back**. The `tisztazando` branch of the same poll loop posts a one-time ⚠ receipt on the channel (`wpc-kerdes.mjs:421-431`, with a comment saying exactly why: a silently stuck question looks like one waiting, and the user believes the tap went through) — but the ✅-missing branch only writes a LOCAL log line (`wpc-kerdes.mjs:432-436`), so the channel side stays silent. Consequence measured in the same logs: the user turned the relay off at 16:42 (machine config now `question_relay.enabled: false`), which released three questions to terminals nobody was watching.
- **fail direction:** silence. The relay's own spec says the terminal is the fallback in every failure — but here the failure is not the transport, it is an answer the channel cannot parse, and every surface the user reads says nothing.
- **fixed when:** a multi-select question answered with option reactions but no ✅ gets the one-time ⚠ receipt on the channel (the `tisztazando_jelezve` pattern, once, not every poll) telling the answerer the ✅ sends the collected picks; a bridge test posts such a question, reacts without ✅, and asserts exactly one receipt reply; with ✅ the receipt does not fire.

### B-184 — terminal-blocking messages that are not `AskUserQuestion` (permission prompts, hook questions) never reach the channel, against the relay's stated rule
- **state:** OPEN — needs its own change (a new hook surface is a contract change → OpenSpec); registered at report time so it does not ride only on this conversation.
- **reported:** 2026-11-19 by the user by dictation, as the rule the relay should satisfy: *"minden terminál blokkoló üzenetnek át kell jönnie"*.
- **measured:** `.claude/settings.json` wires exactly one relay hook — `PreToolUse` matcher `AskUserQuestion` → `set-hook-question-relay`. `grep -i notification .claude/settings.json` returns nothing: a permission prompt ("allow this command?") and any hook-raised blocking question are terminal-only. With the relay on and the user away, such a session sits blocked with nothing on the channel — the exact state the relay exists to prevent, one class of blocking message wide.
- **fail direction:** silence, and it is the common case: permission prompts are the most frequent terminal-blocking message a session raises.
- **fixed when:** with the relay on, a session raising a permission prompt produces a channel notification naming the project and the tool within seconds (notify-only — the answer path stays the terminal), measured by a test post; the relay-off state produces nothing, as the spec requires.

### B-185 — the fleet screen marks an agent "asking you" but offers no one-click jump to it: the owner at the machine must find the tab by hand
- **state:** CLOSED 2026-11-19 by `3f8e59a6` — the header chip renders only while ≥1 agent is asking, carries the pulsing-dot asking colour and a tooltip naming every asking agent, and routes through `goTo` so project selection, latest mode and the enlarged write stay one code path; a second click cycles to the next asker. Proven three ways: `web/tests/unit/fleetAskingJump.test.tsx` (3 cases on the whole-page stubbed-fetch harness: absent when nobody asks, one click switches, second click cycles), the neighbouring fleet unit files 58/58, and a LIVE check on the running dashboard with two real asking sessions — chip showed 2 with both named, one click switched the enlarged view to the asking agent, no layout push (screenshot looked at, per the UI rule).
- **reported:** 2026-11-19 by the user mid-work: *"kellene egy olyan új funkció is, hogy itt a fleeten kapcsol át arra, ami kérdést vár… amikor a gép előtt vagyok, ezt használnám"*.
- **measured:** `web/src/pages/Fleet.tsx` renders the asking state on tiles (the `asking you` branch, ~line 303) and the tab strip carries its pulsing dot (the dot map, ~line 1050), and `findAgent`/`goTo` (~line 3336) already jump the view across projects to an arbitrary agent for lineage — but no control targets the asking agent: `grep -n "asking" web/src/pages/Fleet.tsx` in the header block returns only the tile branch and the dot map. So the state is marked everywhere and actionable nowhere — the asking question stands in a terminal the reader must find by hand, which is exactly the hunt the screen exists to remove.
- **fail direction:** the failure is marked but not reachable, the layout twin of a failure hidden — it looks handled and costs a hunt every time.
- **fixed when:** the header carries a control, visible only while ≥1 agent is asking (never a control that goes nowhere), that switches the view to that agent — cycling when several are asking — and a web test asserts click → the asking agent's pid is the enlarged one.

### B-186 — stepping through asking agents needs a click per hop, and the screen keeps no record of where the reader has been
- **state:** CLOSED 2026-11-19 by `9249581e` — the play control rides the chip (5 s step through the askers, pause stops it), and back/forward replay the recorded (project, enlarged) path with a truncating forward tail. Proven: the extended `fleetAskingJump.test.tsx` (5 cases — auto-step under fake timers, the back/forward walk), neighbouring fleet files 89/89, `tsc -b` clean, and a live check on the running dashboard: chip + auto + the back/forward pair rendered, back enabled-state transitions correct with a real asking session present (screenshot looked at).
- **reported:** 2026-11-19 by the user mid-work, right after the asking chip shipped: *"kellene egy olyan gomb a mostani mellé, hogy automatikusan lépeget — ne kelljen rákattintanom… sőt kellene egy prev és next gomb is, ami az előző és következő nézetre áll át — mint régen volt a böngészőkön az oda-vissza"*.
- **measured:** `web/src/pages/Fleet.tsx` after B-185 — the chip cycles only on click (`jumpToAsker` per click), and nothing records view switches: `grep -n "viewHistory\|viewBack\|viewForward" web/src/pages/Fleet.tsx` returned nothing, so a jump to an asking agent erased the reader's place with no way back. Two costs: hands-on clicking per agent when several ask, and a lost position after every jump — the hunt B-185 removed, back by the back door.
- **fail direction:** friction that scales with the asking count, and a position that cannot be recovered — the reader's place is destroyed by the very control meant to help them.
- **fixed when:** a play control next to the chip steps through the askers hands-free (interval-driven, pause stops it, both unit-tested with fake timers), and back/forward replay the recorded view path browser-style (push on every effective (project, enlarged) change, navigation applies without pushing, fresh push truncates the forward tail — unit-tested on the whole-page harness, plus a live check on the running dashboard).

### B-187 — a prose "NEED INPUT:" wait at turn end is invisible to the fleet: the tile reads done while the agent actually waits for the owner
- **state:** OPEN — belongs in the same change as B-184 (blocking states not surfaced); registered separately because the surfaces and the checks differ.
- **reported:** 2026-11-19 by the user with a screenshot: *"és az ilyen NEED input sem jelez jelenleg"*.
- **measured:** the screenshot shows a session whose last act is a yellow `● NEED INPUT:` prose paragraph (a Vercel/GitHub sign-in request to the owner), turn ended at 17:22 (`Sautéed for 2m 34s · done`). The fleet's asking state is measured from OUTSTANDING QUESTION TOOLS in the transcript — a prose wait leaves no tool open, so the tile shows done/quiet while the agent is blocked on a human. The wait-detect Stop hook exists precisely to convert such a turn into a re-asked question; why it did not here (hook unwired in that project, or the classifier judged DONE) is the first thing to measure at fix time — the screenshot's project and session id are in the paste the user pointed at.
- **fail direction:** silence again, and it is the agent's OWN declared wait: the marker is deliberate output convention, not a guess. Two distinct fix surfaces, to be kept apart in design: (a) the log scanner may read a final-turn `NEED INPUT:` marker as a DECLARED waiting state (marked as its own state, never conflated with the tool-outstanding measured asking); (b) the wait-detect path must be audited per project the way B-182 audited the relay hooks — a wired-but-not-converting hook is a defect of its own.
- **fixed when:** with a session ending its turn on a `NEED INPUT:` marker, the fleet tile names the wait within one discovery cycle (its own state or mark, per ui-quality: where the reader stands), and the project's wait-detect wiring + classifier verdict are on record for that same turn; the tool-outstanding asking state is unchanged for question-tool waits.

### B-188 — a permission prompt raised BY a hook shows only in the terminal: the hook's own reason reaches no channel, and the Yes/No has no answer path
- **state:** OPEN — (b) fix landed in `b5400694` (change `relay-answerable-blocking-points`; sandboxed live run passed on 2.1.330), closes after the real-channel acceptance (its task 6.3); (a) the hook's own reason is still the hook owner's `--text` adoption.
- **reported:** 2026-11-19 by the user with a screenshot (an `aiplus-bash-guard` PreToolUse confirmation with its full explanation and a Yes/No picker): *"ennek is meg kellene jelennie, mármint a pontos üzenetnek és hogy mit választok? az még nem, ugye?"*.
- **measured:** the runtime's notification event carries a generic sentence only (32 characters, measured); the hook's own reason text is prompt-UI-only — `grep -rl "aiplus-bash-guard" ~/.claude/projects/*/` over every transcript on the machine returns only the session that QUOTED the screenshot, so no transcript carries hook outputs and the notify carrier cannot recover them. The command summary IS carried (enrichment, `365717ab`); the reason and the choices are not.
- **fail direction:** the owner sees that something asks but not why, and cannot answer from where they are — the prompt keeps blocking a session they may not be sitting at.
- **the reachable half is shipped:** the carrier's `--text` mode (same commit series, 2026-11-19) — a hook that returns an "ask" can send its own reason through the same switch and outbound in one line. Live-proven. Adoption is the family plugin's move (the guard's hooks call it beside their "ask" return).
- **fixed when:** (a) a hook-raised confirmation's own text reaches the channel with the command named (via `--text` adoption), and (b) a Yes/No picked on the channel resolves the waiting prompt — measured by a real guarded command producing both, with the terminal as fallback when the channel is off.
- **re-measured 2026-11-22 — the answer path for (b) EXISTS in the runtime and is unused.** Throwaway interactive session (Claude Code 2.1.330, `--permission-mode default`, tmux, scratch tree; hooks logging to a file): a `PermissionRequest` hook fires for a plain permission prompt AND for a prompt raised by a PreToolUse `ask` (both logged, 09:58:09 and 09:59:02); the dialog is DRAWN while the hook runs (screen captured mid-hook); the hook's `{"decision":{"behavior":"allow"}}` after 15 s closed the dialog and the tool ran (`Allowed by PermissionRequest hook` on screen). Payload carries `tool_name`, `tool_input`, `permission_suggestions` — NOT the asking hook's reason, so (a) still needs `--text`. Two traps measured the same run: answering in the TERMINAL first does not stop the hook (no SIGTERM; it ran on and answered 10 s later, into nothing) — so a channel post outlives its prompt unless the carrier withdraws it; and nothing in set-core wires `PermissionRequest` (`grep -rn PermissionRequest bin lib .claude` = 0).
- **re-measured 2026-11-27 on the real channel — (b) delivers, (a) is still the gap.** A PreToolUse `ask` from the family plugin's bash guard in a consumer session: `relay.log` 15:43:24 `question relay permission [215ec2b5]: handed over … waiting`; `auto-answer.log` 15:43:35 `permission via fork — Q1=excluded` (never written, as designed); the forward's record shows the post went to the chat channel at 15:43:33 with options `["Allow", "Deny"]`. Nobody answered there; at 16:05:16 `released from the fleet` (the owner pressed Enter in the fleet terminal after 22 min). The post carried `🔐 Permission asked — <project> · <sid>` and the command cut at ~200 characters, which stops before the guarded part. It did NOT carry the guard's reason, which was a false positive: a change name `scheduled-publish` passed as an argument matched the guard's publish-word pattern, reported to the plugin's owner on the bus. The owner's words on seeing the terminal prompt: *„ezt is tudnunk kellene feldobni hogy ott válasszak … onnan utasítani vagy automatikusan"*. So the next step is (a) inside the Allow/Deny post, not a separate notification.
- **(a) carrier shipped 2026-11-27 (change `relay-permission-reason`):** `set-hook-notify-relay --ask-reason` stores a hook's reason keyed by session + hash of (tool, canonical input); `permission_question` shows `Why it asks (<source>): <reason>` for exactly that call (≤ 600 s, once) and the Bash command up to 1200 characters with a cut marker. 15 tests in `tests/unit/test_relay_ask_reason.py`, 13 failing on the old code. Announced to the family plugin's owner on the bus. Still open: adoption by the guard and the live acceptance (task 5.2), which closes (a).
- **adopted and measured on this machine 2026-11-27:** the family plugin's guard calls the carrier from devkit 0.24.1 (`spawnSync`, 1.5 s, SIGKILL, output ignored). Driven by hand with a PreToolUse payload and a scratch `SET_QUESTION_RELAY_DIR`: `node … --change scheduled-publish` → no decision (the false positive is gone), 0 reasons stored; `X=aiplus-release; $X publish v9` → `ask`, 1 reason stored; `permission_question` for the same session + input then printed `Why it asks (bash-guard): [aiplus bash-guard] This cannot be taken back: …` and the record was consumed (0 left). So the guard's stdin and the PermissionRequest payload hash to the same key. Still open for closing (a): the same seen on the real phone post from a session restarted on 0.24.1.

### B-189 — an agent looking for a running session by its fleet tab label finds nothing: fleet discovery and the agent-facing surfaces diverge
- **state:** OPEN
- **reported:** 2026-11-19 by the user with a screenshot: an offer-drafting agent in a downstream project asked where the "video-genoffice" tab's measurement results are — *"a „video-genoffice" fület nem találom a gépen futó sessionök között"* — while the fleet screen of the SAME machine shows the tab live. User's words: *"nem találta a fül alapján az agentet"*.
- **measured:** `GET /api/fleet/agents` returns the session as a live agent (label `video-genoffice`, project `itline-ai-plus`, pid, session id, state quiet); the agent bus returns zero seats matching (the session never enrolled); the agent's own searches (listed a directory, ran shell commands) found it by no surface it reached. So the fleet's discovery sees what the agent-facing surfaces do not, and an agent cannot answer "does session X run here?" for a session the dashboard plainly shows.
- **fail direction:** the dashboard knows, the agents do not — the same machine answers two different truths to its human and its agents, and an offer thread stalls on it.
- **the direction set by the user's own doctrine (CLAUDE.md, 2026-08-19):** the agent bus's coverage is not a defect to route around with a second transport — *enrolment is its own module, and a surface that finds an unreachable agent offers enrolment, never a parallel path*. So: (a) the fleet's discovery gets an agent-readable surface (CLI or MCP) answering "which sessions run here, by tab label, pid, session id"; (b) on a hit that is not a seat, the surface OFFERS enrolment instead of pretending the session is unreachable; (c) no second message path is built.
- **fixed when:** an agent (or the user) asks the surface for `video-genoffice` and gets the same truth the dashboard shows — label, project, pid, session id — plus the enrolment offer while it is not a seat; a session that IS a seat answers through the bus as it does today.

### B-190 — a session that finished its turn and waits for the next instruction cannot be continued from the channel, and a DONE turn reaches the channel only as a generic idle line
- **state:** OPEN — fix landed in `b5400694` (change `relay-answerable-blocking-points`; sandboxed live run passed on 2.1.330: DONE turn posted, channel answer woke the session, typed prompt superseded, session close removed the record); closes after the real-channel acceptance (its task 6.4).
- **reported:** 2026-11-22 by the user, extending a coverage check of the relay: *"és ha végzett és utasítást vár hogy folytassa a session azt is vegye észre és jöjjön kiértesítés és folytathassam és/vagy adja be azt amit ajánlana a claude code is inputnak"* — together with *"minden hook és gate megszakítás is a wpc-kerdes-en keresztül tudjon átjönni és folytatódni"*.
- **measured:** `set-hook-wait-detect` acts only on a WAITING verdict (re-ask → question relay); a DONE verdict ends silently (`relay.log` 2026-11-21: four `classified DONE`, no outbound line after any of them). The only channel trace of a finished session is the runtime's idle `Notification` (notify-only, `delivered (28 chars)` lines), which has no answer path. The continuation mechanism exists in the runtime and is unused: in the 2026-11-22 throwaway session a Stop hook with `asyncRewake: true` ran in the background, exited 2 twenty seconds after the turn ended, and the IDLE session woke and executed the stderr text as an instruction (`Stop hook feedback` + the command run, on screen). Claude Code's own suggested next prompt is NOT available to a hook: not in the Stop payload, and the transcript carries no such entry (`grep '\"suggestion\"'` hits only `level: suggestion` on stop-hook summaries) — so "what Claude Code would suggest" has to be produced by set-core's own classifier call, labelled as such.
- **trap measured with it:** an armed background Stop hook is NOT cancelled when the owner types a new prompt — two hooks armed at 09:59:42 and 09:59:49 BOTH rewoke (10:00:02, 10:00:09), the first one after its turn had already been superseded. A channel answer arriving after the owner moved on would inject a stale instruction, so the carrier must check the session is still at the turn it was armed for before waking it.
- **fail direction:** silence again — a finished agent idles until somebody walks to its terminal, and the channel that announces it cannot act on it.
- **fixed when:** with the relay on, a turn classified DONE posts one channel item naming project, session and a short summary, with 1–3 suggested next steps (classifier-made, marked as suggestions) plus free text; an answer wakes that session and it continues with the answer as its instruction; an owner prompt typed in the terminal first withdraws the item and the late answer is dropped with a log line — each measured on a live session, with the terminal fully usable throughout.

### B-191 — the `sonnet` and `haiku` shorthands still launched Sonnet 4.6 and Haiku 4.5 months after 5.5 shipped, and this machine's provider file kept them there
- **state:** CLOSED 2026-11-22. The shorthands, pins and price rows landed in `677ad872`. The machine-file half landed in change `model-ids-follow-releases`: migration no longer copies the table, `set-providers refresh` brings an old copy along, and the check reports stale pins. Evidence: on this machine `set-providers show` resolves `sonnet` to `claude-sonnet-5-5` and `haiku` to `claude-haiku-5-5`; `set-providers upstream --refresh` says `current` and exits 0; the shorthand-currency test catches the `sonnet` to 4-6 mutation. Scope, measured: Claude Code's own `sonnet` alias was already 5.5, so only launches that translated through set-core's mapping ran 4.6.
- **reported:** 2026-11-22 by a peer session at the owner's word (verbatim: *„oké van egy komoly hiba SET és felteet vagy a csaladi project artifact sonet 4.6 reviewert használ... nem sonet legújjabbat kellene? miért nem frissült?"*), with three places named. All three verified here before entry.
- **measured:** `DEFAULT_MODEL_IDS` mapped `sonnet` → `claude-sonnet-4-6`, `sonnet-1m` → `claude-sonnet-4-6[1m]`, `haiku` → `claude-haiku-4-5-20251001`; `bin/set-common.sh` mirrored them; `~/.config/set-core/providers.json` carried the same values in its own `model_ids` block. `set-providers upstream` already said `behind` (*"Anthropic lists claude-sonnet-5-5, which set-core does not ship; `sonnet` currently resolves to claude-sonnet-4-6"*, same for haiku) and exits 1 on it — but nothing that fails ran it. Only `opus` had ever been moved by hand (`b0af9885`, `108366ae`). The CLI accepts the new ids: `claude -p --model claude-sonnet-5-5`, `…-5-5[1m]`, `claude-haiku-5-5` each answered, `modelUsage` naming the same id.
- **found with it:** `cost.py` priced Opus 5.5 through the `claude-opus-5` prefix at $5/$25 (actual $4/$20, page read 2026-11-22), because `_resolve_rates` took the FIRST prefix in table order; and the 5.x cache-read multipliers (0.05x Opus/Sonnet 5.5, 0.025x Fable/Mythos 5.1+) were not representable.
- **fail direction:** silent downgrade — every `model: sonnet` reviewer and verifier ran a previous-generation model while the config read as "the current Sonnet".
- **fixed when:** `sonnet`/`sonnet-1m`/`haiku` resolve to the 5.5 ids in Python and bash; a unit test fails when a family shorthand points below the newest release the table ships (mutation: `sonnet` back to 4-6 → that test fails); `set-providers upstream` reports `current` against the live overview; and this machine's `providers.json` follows the shipped default without a hand edit.

### B-192 — every continuation question was withdrawn 3–6 s after it was posted, so the owner saw only the one-way idle line and could not continue the session from the channel
- **state:** CLOSED 2026-11-22. Fix `d9b1071c`: the live-carrier test matches the shared `set-hook-` prefix, so a reader older than a carrier keeps its record; the new unit test fails with the old name list put back. set-web restarted on it (22:08:17). Real channel, 22:08–22:09: probe session 712791fb's continuation stayed open (record present a minute later, no `has no live hook` line in set-web's journal), the owner answered on Discord, and the session woke and acted (`answered on the channel` → `waking the session with the channel answer`). Earlier note, kept: cause first removed from the running service by the set-web restart at 2026-11-22 19:43 (pid 2724294 runs the code with all four carrier marks); the relay itself has been off since 14:26 (`fleet api: question relay off`), so no live post has been measured since. Closes with the real-channel acceptance of `relay-answerable-blocking-points` (tasks 6.3/6.4).
- **reported:** 2026-11-22 by the user, by dictation: the fleet posted on the channel that a session had stopped (a git hook stopped it), but *„nem tudtam a Discordos üzeneten tovább tolni … nem volt választási lehetőség, hogy … menjen tovább"*.
- **measured:** `relay.log`: five continuations (12:32–14:21; sessions c9e8a3eb, bc2da684, 200f0d99, d24bdf26, c79f2548) each logged `handed over … waiting` and then `waiting record replaced or removed; released` 3–6 s later; for c79f2548 a one-way `notify … delivered (201 chars)` followed at 14:22:15 — the message the owner saw. `journalctl --user -u set-web`: at each of those moments set-web pid 20378 logged `waiting record <session>.json has no live hook (pid …); removed`. `list_waiting` decides "live" by matching the carrier's `/proc/<pid>/cmdline` against a list of marks; `continue-relay` and `permission-relay` entered that list in `b5400694` (10:33), and pid 20378 was still running the earlier code, whose check knew only `question-relay`. The bridge reads a removed record as a release and closed each post.
- **fail direction:** silence wearing a success — the post appeared and vanished, the carrier logged a clean release, and the owner got the old answerless line. Same class as "a shipped commit is not a running system": the rollout (`eced75f6`, "unwired: 0") was recorded without restarting the long-lived reader that deletes records.
- **design weakness it exposes:** the live-carrier test is a second copy of the carrier list, held by a different process than the carriers. Any new carrier is deleted by any reader older than it. A mark every carrier shares (the `set-hook-` prefix), or a mark the record itself names, would not have depended on the reader's age.
- **fixed when:** with the relay on, a DONE turn's continuation post stays open until answered or superseded (no `has no live hook` line for a live carrier in set-web's journal), an answer wakes the session; and a unit test holds that a reader does not remove a record whose carrier name it was not built with.

### B-381 — the heavy runner offloads set-core's pytest to a host that has no project environment, and the run dies there with "No module named pytest"
- **reported:** 2026-12-09 by this session, on the first green-run attempt of change `gemini-model-connector`.
- **measured:** `set-run-heavy -- python3 -m pytest tests/unit/test_set_glm_cli.py … -q` was decided onto `itldev1` (`heavy_runs.prefer remote`) and failed there in seconds with `/usr/bin/python3: No module named pytest`. This repo's test recipe runs `.venv/bin/pytest` — a uv venv created at this tree's path (`pyvenv.cfg`: uv 0.9.24, CPython 3.14.3) — which the host copy does not have, and nothing in the offload provisions it, skips on its absence, or hands the run to a host that can take the project. The runner itself reported the command's exit faithfully; the exit-0 the session first saw came from its own `| tail` pipe, not from the runner.
- **fail direction:** capacity lost, not a wrong verdict — the workaround (`--local --because "the tree-local .venv"`) keeps set-core's suites off the host's 8 free slots, and every future session rediscovers the gap the slow way.
- **fixed when:** `set-run-heavy -- python3 -m pytest tests/unit/test_set_glm_cli.py -q` (or `.venv/bin/pytest …`) goes green ON a host — the host copy gets the project env (provisioned by the sync, a host `before` hook, or a persistent host-side venv) — and the same command no longer needs `--local --because` to run.

### B-383 — a slow first sync of `set-run-heavy` prints nothing, so it looks hung
- **reported:** 2026-12-17 by a consumer project's session, over the bus.
- **measured:** their run: 191 MB of a 1.4 GB git directory moved in ~15 min with empty output. In `heavy_runs._rsync` the rsync runs with `capture_output=True`, so no progress reaches the caller. The cause of the long transfer (a new slot receiving the whole `.git`) is handled by `seed_command`; the silence is not.
- **fail direction:** a working run reads as a hang and is killed.
- **fixed when:** a sync that takes more than a minute prints what it is doing to stderr.

### B-384 — a `node_modules` symlink in a worktree is not handled on the host
- **reported:** 2026-12-17 by a consumer project's session, over the bus.
- **measured:** relayed, not re-measured here: the synced worktree kept a symlink pointing to a path on this machine; removing it let the host run its own install.
- **fail direction:** the run fails or uses nothing on the host.
- **fixed when:** a worktree with a `node_modules` symlink offloads and installs on the host.

### B-385 — set-core's own offload fails at prepare on `ERR_PNPM_IGNORED_BUILDS`
- **reported:** 2026-12-22 by this session.
- **measured:** `set-run-heavy -- .venv/bin/python -m pytest tests/unit/test_heavy_runs.py` → `Ignored build scripts: esbuild@0.27.4`, `prepare on itldev1 failed (exit 1)`, then the run fell back to this machine.
- **fail direction:** capacity lost, the run still happens here.
- **fixed when:** the same command runs on the host.
- **state:** fixed 2026-12-24 in this machine's set-core prepare (`--config.strict-dep-builds=false`, local config): a run prepared and passed on the host, 404 tests.

### B-386 — nothing keeps a heavy-run host's checkout of a shared dependency current
- **reported:** 2026-12-22 by a consumer project's session, over the bus.
- **measured:** on the first host, the checkout a consumer's gate reads its family rules from was at a commit of 2026-12-05 (devkit-v0.28.1) while upstream was at devkit-v0.28.10; offloaded gate runs failed on the rules check. Fast-forwarded by hand on 2026-12-22; both machines then named the same release.
- **fail direction:** offloaded runs fail with a verdict about the tree that is really about the host.
- **again:** 2026-12-23, a consumer project: offloaded gate runs failed (host at `devkit-v0.28.10-19`, the reporter's machine at `v0.28.11`). Fast-forwarded by hand again, to `devkit-v0.28.11-8`. Second hand fix in two days.
- **fixed when:** the host copy is brought up to date by the runner or a sync step, shown by a host that was behind passing the next offloaded run.

### B-387 — `set-run-heavy` under `prefer remote` falls back to local immediately when a remote host is momentarily above `max_load_per_core`
- **reported:** 2026-12-22 by this session, while diagnosing a local load spike (load 62, 49 runnable processes).
- **measured:** in `lib/set_orch/heavy_runs.py` (`_host_decision` lines 618–621 and `decide` lines 667–670), a host with a free slot whose 1-minute load per core exceeds `max_load_per_core` is NOT added to `reasons.full`. Right after a prior remote run finished (load per core 2.68 decaying on the remote host), the next heavy run waited only `0.7 s` and fell back to `local`, running an 8-way parallel test loop (80 concurrent processes) on the desktop and driving local load to 62.
- **fail direction:** fail-local — defeats `heavy_runs.prefer remote` whenever a remote host's 1-minute load average is still decaying from the previous run, dumping heavy runs onto the desktop without waiting up to `max_wait_s`.
- **fixed when:** under `heavy_runs.prefer remote`, a reachable host rejected solely for transient load (`load > max_load_per_core`) is treated as busy (waited on up to `max_wait_s`) before falling back to local, proven by a unit test that fails without the fix.

### B-388 — concurrent `set-run-heavy` runs from the same worktree race on remote `prepare` in the shared host directory
- **reported:** 2026-12-22 by this session, while diagnosing two stuck `set-run-heavy` runners.
- **measured:** two parallel `set-run-heavy` calls from the same worktree both targeted the same remote directory on the offload host and triggered `prepare` simultaneously; one failed with `npm error code ENOTEMPTY` (`exit 217`) and the other with `sh: 1: tsc: not found` (`exit 127`), causing both to fail offload with `TransportError` and fall back to local.
- **fail direction:** offloaded runs corrupt each other's remote `node_modules` and fall back to local.
- **fixed when:** remote `sync`/`prepare` for the same `(host, remote_dir)` is serialized (per-directory lock on the host or runner) so concurrent runs from the same tree wait for an in-flight prepare instead of running two installs in the same directory.

### B-397 — an offloaded run with a quiet stretch loses its ssh connection, and exit 255 reads as a failed run
- **reported:** 2026-12-23 by a consumer project's session, over the bus.
- **measured:** `client_loop: send disconnect: Broken pipe`, exit 255, twice on 2026-12-23 (a DB suite, `npm test` in a release gate) and once the night before; `SSH_OPTS` in `lib/set_orch/heavy_runs.py` had no `ServerAliveInterval`.
- **fail direction:** fail-closed — a gate fails with no test having failed.
- **change:** alive probes (15 s, 8 unanswered) on every ssh and rsync call; a 255 now prints that the code is ssh's own and not a test result. The exit code is unchanged.
- **fixed when:** a quiet offloaded run longer than the ones that dropped ends with its own exit code. Not yet seen: the unit tests show only that the options and the notice are there.

### B-398 — the leak gate reported `ok` on content it never read
- **reported:** 2026-12-23 by a consumer project's session, over the bus, from a review that reproduced each with fake tokens.
- **measured:** one finding per line (a deny term hid a token, then was dropped in a private repo); the pre-push hook took another remote's ref as base; quoted paths, `diff.noprefix`, `mnemonicPrefix` and a `-diff` attribute hid changes; staged and range mode read the working tree; UTF-16/32, after a NUL, past character 4000 and symlink targets were skipped; only the net diff of a push was read; no credential check on commit or tag messages; `sk-proj-` keys did not match.
- **fail direction:** pass.
- **state:** fixed 2026-12-23 in `bin/set-leakscan`; the new tests in `tests/unit/test_leakscan.py` fail against the old scanner. A repository's installed pre-push hook keeps the old base until `set-leakscan --install-hooks` is re-run there.
- **fixed when:** every registered repository's pre-push hook names `refs/remotes/${remote_name`.

### B-399 — the agent leak gate does not scan everything a command commits or pushes
- **reported:** 2026-12-23 by the review of the B-398 fix (read from the code, not run).
- **measured:** `bin/set-hook-leakscan` scans before the command runs, so `git add x && git commit --no-verify` and `git commit --no-verify -a` are judged on the index as it was; `git push <remote> <other-branch>` is judged on HEAD.
- **fail direction:** pass, only where the git hooks are skipped or absent.
- **fixed when:** tests drive both commands through the agent hook and it refuses them.
- also open: a `literal:` allow entry on a line's first match hides a later match of the same category.


### B-404 — a binary file in the tree made a strict release scan refuse
- **reported:** 2026-12-24 by a consumer project's session, over the bus.
- **measured:** since B-398 `set-leakscan --json` put "N binary file(s) searched for credentials only" into `gate_notes`; the AI+ release kit's `leakscanStrict` refuses on any gate note, so a public release of a tree with an image exited 4.
- **fail direction:** fail-closed.
- **state:** fixed 2026-12-24: the line is in the new `info_notes` field and still printed on stderr.
- **fixed when:** `test_a_binary_file_is_named_in_the_report` passes (it fails on the old scanner) and the reporter's release scan of the same tree exits 0.

### B-405 — two runs of one fresh tree prepare the same offload folder at the same time
- **reported:** 2026-12-24 by a consumer project's session, over the bus.
- **measured:** two runs of one fresh worktree started together both ran `npm ci` in the same host folder and broke each other (`Cannot find module …/esbuild/install.js`, exit 1); the runner then fell back to the local machine and ran in the live working tree. In the code, `sync` and `prepare` in `lib/set_orch/heavy_runs.py` take no lock (read, not reproduced here).
- **fail direction:** fail-closed, plus a run on a tree that is being edited.
- **fixed when:** a test starts two runs of one tree and prepare runs once, the second waiting for it.

### B-412 — a run stopped while its host does not answer keeps its workers there
- **state:** closed 2026-12-26: `stop_remote` in `lib/set_orch/heavy_runs.py` now records unreachable stops under `state_dir()/pending-stops/<host>--<tag>`, and both `_host_decision` (after a reachable probe, even when load exceeds `max_load_per_core`) and `_run_remote_inner` call `sweep_pending_stops` (stopping at the first failure, validating `set-heavy-*` tags, and verifying a recorded PGID still belongs to `<tag>` before signalling it). Held by `test_b412_unreachable_stop_is_recorded_and_swept_by_next_run`, `test_b412_stale_pgid_mark_does_not_kill_unrelated_process_group`, `test_b412_high_load_host_still_sweeps_pending_stops_during_decision`, and `test_b412_sweep_stops_at_first_unreachable_failure` in `tests/unit/test_heavy_runs.py` (reviewed `GO` via `set-verdict code-reviewer`).
- **reported:** 2026-12-24 by a consumer project's session, over the bus: 8 test workers of a stopped local run held a rented host's memory until a session stopped them by hand.
- **measured:** read in the code, not reproduced: `stop_remote` in `lib/set_orch/heavy_runs.py` makes one ssh attempt; on failure it prints that the process group is recorded in the run-groups file on the host and returns False, and no caller of it retries.
- **fail direction:** fail-open: the run reads as ended while it still uses the host.
- **fixed when:** a test stops a run while the host is unreachable, and the next run that reaches the host kills the recorded group.

### B-413 — a permission prompt of a background subagent was not seen by the watchdog
- **reported:** 2026-12-24 by a consumer project's session, over the bus: two lead sessions stood on a prompt and `permission-park` reported nothing.
- **measured:** in the first session two background subagents each had a `Bash` call open for about 1,000 s in the reported window, while the lead's own log had no open call; the probe needed a tool time, which a quiet lead has not. The second session is NOT explained: neither its log nor a subagent log shows a call that waited.
- **fail direction:** silent.
- **state:** fixed 2026-12-24 for a lead that the runtime records as waiting for a permission. That the runtime records a subagent's prompt on the lead this way was not observed live.
- **fixed when:** `test_permission_park_sees_a_prompt_with_no_open_call_in_the_main_log` passes (it fails without the fix) and a live subagent prompt raises a notice.

### B-414 — with the question relay off, a parked agent reaches the owner only as a header finding
- **reported:** 2026-12-24, same report.
- **measured:** `tell_owner` returns False when the relay is off, and the probe then records a finding; a live requester seat is told instead of the owner. The dashboard offers Allow/Deny through the relay only.
- **wanted:** a notice the owner sees with the relay off, and the held command with Allow/Deny beside the agent. New behaviour: an OpenSpec change.
- **fixed when:** with the relay off, a parked prompt shows its command and can be answered from the dashboard.

### B-415 — a session killed by systemd-oomd raises no finding
- **reported:** 2026-12-24, same report (a scope killed at 14:08).
- **measured:** `permission-park` and the other probes read live agents; no probe was found that reads the journal for an oomd kill (searched `fleet_watchdog` for `oomd`).
- **fail direction:** silent.
- **fixed when:** a killed agent scope raises one finding within a tick.
