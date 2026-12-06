# Unfinished threads — finding the work that was asked for and never finished (2026-12-06)

**The ask** (owner, dictated 2026-12-06): work gets started in one agent or several and then
stops — a session ends, nothing carries it on, a machine restarts, a compact or a handoff drops
it — and almost nothing ever collects what should have been done. Handoff files sit untouched.
He wants a fleet function that analyses sessions afterwards, cheaply, with scripts and a cheap
model: *„megtaláljuk, mik azok a szálak, amik nem lettek befejezve, vagy el vannak hagyva"*,
per project, with projects that depend on each other, and *„jó lenne a GLM-et úgy rendesen
terhelni"* — if GLM can do it.

This document measures what is there to find, tests whether GLM can find it, and proposes what
to build. It changes no code.

## The answer in short

1. **It is worth building, and most of it needs no model.** Six places on this machine already
   record unfinished work in a structured form. Nothing reads them together.
2. **GLM can do the part that needs reading.** On three real sessions it named 25 open items;
   19 carried a quote that is word for word in the session. Of 10 checked by hand a week later,
   5 were still open and 5 had been finished since — by a commit or a register entry that a
   script can read.
3. **So the shape is four steps:** a script collects, GLM finds, a script checks the trace,
   Sonnet judges the short list. It is the shape `set-glm-review` already has.
4. **It must not be one more list to open.** The fleet's own measurement on 2026-10-29 was that
   a visible question is answered in 3 minutes and a list nobody opens waits for weeks. The
   result goes onto the surfaces that are already open: the now card, the fleet header, the
   Discord relay board.
5. **A thread is a record with a quote and a trace**, kept in the project's own gitignored
   `.set/`, and it leaves the list only with evidence — like a bug register entry.

## What was measured

All counts are from this machine on 2026-12-06. The scripts are in
[`scripts/`](scripts/) (`thread_*.py`); they print counts and never content.

| what | result | how |
|---|---|---|
| session transcripts, last 7 days | 1476 files, 3.19 GB; 659 of them headless (`sdk-cli`) | `thread_session_scan.py 7` |
| sessions a person drove (two or more typed prompts) | **236**, in 27 project trees, 1.06 GB | same |
| the same sessions reduced to what the person said and what the agent concluded | **7.1 MB — 0.67 % of the raw size**; median 17.5 KB, p90 70 KB per session | same |
| how those sessions ended | 198 on a closing statement, 14 cut off inside a tool call, 11 on a prompt nobody answered, 3 with no closing text, 10 too recent to judge | same |
| scan time for the 7 days | 9 s | `time` on the script |
| sessions with a dictated prompt | 32 sessions, 44 dictations in 7 days | grep for the `/dd` command record |
| handoff files written in 31 days | **157** distinct ids | `thread_handoff_pickup.py` |
| … whose header never entered another session, by any carrier | **24 (15 %)**, 21 of them older than 7 days | same |
| … never opened by an explicit `Read` or `/handoff <id>` in another session | 104 | first version of the same script |
| handoff files on disk in all registered projects | 845 in 34 of 74 projects; 309 older than 30 days | `find` over the registry's paths |
| OpenSpec changes with a `tasks.md`, all registered projects | 486; **383 have open tasks (4842 tasks)**; 317 are partly done; 283 not touched for 14 days | `grep -c '^- \[ \]'` and the file's mtime |
| fleet work mandates, 13 days | 482; 476 ended — 449 `agent-done`, 17 `stopped`, 10 `ended`; 295 carry a `done_when` | `fleet-mandates.json` |
| fleet idle-close records | 44; the `open_work` field is present on every one and reads `unmeasured: not-declared` on every one, so there is nothing to collect from it today. *(Corrected 2026-12-06 while implementing: the first reading counted a non-empty field as content.)* | `fleet-closes.json` |
| requests between projects | 870; 711 answered, **103 failed, 39 held**, 17 withdrawn | `fleet-engagements.json` |
| person sessions in trees where GLM is not allowed (`glm_read.deny`) | 82 of 236 (34 %) | project directory name against the deny pattern |

Two of these are proxies and say so: "not touched for 14 days" is a file mtime, which a
checkout resets; and "the header entered another session" shows that a session saw the
handoff, not that the work in it was done.

## What the measurements say

### 1. Most unfinished work is already written down — in six places nothing reads together

| source | what it holds | model needed |
|---|---|---|
| open OpenSpec changes | the tasks not ticked, and how long the file has been still | no |
| handoff files | section 1 "Open work" (a table), section 3 "Blocked", section 5 "Next steps" — a fixed template | no for "nobody took it up"; yes for "is item 3 done" |
| the mandate record | why each agent was started (`goal`), and `done_when` on 61 % of them | no |
| idle-close records | `open_work` at the moment the fleet closed a session — unmeasured on every record today | no |
| the engagement ledger | a request to another project that failed or is held | no |
| the bug register | entries whose state is open | no |

This repository is its own example. `session-distillation` was planned on 2026-08-22 and
stands at 0 of 52 tasks. `fleet-waiting-on-you` stands at 17 of 33. Both are visible to
`grep`; neither is on any screen.

### 2. What is only in a session reduces to under 1 % of its size

A transcript is mostly tool input and output. What a person asked for and what the agent said
at the end of each turn is 0.67 % of the bytes. A week of every person-driven session on this
machine is 7.1 MB, about 2 million tokens. Reading that is cheap on any model.

One thing the reduction must not lose: **a dictated prompt arrives as the result of a tool
call, not as a typed prompt.** The first version of the reducer dropped every dictation,
including the one that asked for this research. `thread_session_digest.py` now carries them
as `PERSON (dictated)`.

### 3. A script alone is wrong in both directions — three times in this research

Each of these was a first measurement that a second one corrected. They are kept here because
the wrong pattern is what a later implementation would reach for first.

- **"Sessions cut off inside a tool call: 159 of 584."** The count let SDK-driven runs in
  (auto-answer forks, headless verdicts), which are killed mid-call by design. Counting only
  sessions with two typed prompts gives **14 of 226**.
- **"Handoffs picked up: 143 of 146."** Measured as "the id appears in another session's
  transcript". A plain `ls` of the handoff folder puts every id into a session. Over-reports.
- **"Handoffs never opened: 104 of 157."** Measured on `Read` calls and `/handoff <id>`. The
  auto-clear cycle injects the handoff through a `SessionStart` hook, which is neither.
  Counting the handoff's header in any record of another session gives **24 of 157**.

And the signals that do not exist: no session ended on a question mark (1 of 236 — agents here
are told not to end on one), and there is no todo-list tool in use, so "open todo items at the
end" is zero by construction.

The conclusion is the design: a script finds **where to look**, cheaply and completely. It
cannot say whether a piece of work was finished.

### 4. GLM finds open threads, with a quote that can be checked

Three set-core sessions, 7 to 10 days old, were reduced with `thread_session_digest.py` and
given to `set-glm -p --model glm-5.3`, one at a time, with
[`thread_finder_prompt.txt`](scripts/thread_finder_prompt.txt). The prompt asks for one JSON
line per open item with a title, a **verbatim quote**, a state and a trace a script could
check.

| session | digest | input / output tokens | wall | items | quote word for word in the digest |
|---|---|---|---|---|---|
| 1 (30 prompts) | 28.2 KB | 23 874 / 7 536 | 154 s | 11 | 10 |
| 2 | 13.7 KB | 20 009 / 4 202 | 69 s | 8 | 5 |
| 3 | 17.7 KB | 21 097 / 4 457 | 84 s | 6 | 4 |

- **19 of 25 quotes are exact.** The 6 that are not are dropped by a string comparison. This
  is the admissibility rule `set-glm-review` already uses, and it is what stops a finder from
  inventing.
- **16 100 of the ~20 000 input tokens are the harness**, measured with a one-word prompt. The
  digest itself is 4 000 to 8 000 tokens. Several sessions of one project in one call, or a
  direct API call, removes most of the cost.
- **10 items were checked by hand against today's repository.** 5 are still open: two changes
  that each wait for a live trial (one of them holds a bug open in half), the archive of both,
  one open bug, one bug fixed upstream and not deployed. One of these five had a quote that
  was not exact, so the gate would have dropped a true item. 5 were finished after the
  session: three bugs marked fixed in the register, a follow-up measurement that exists as a
  document, a push. **All 5 are readable by a script** — a register state line, a file,
  `git log origin/main..HEAD`.
- The states GLM assigned were usable: `waiting-on-person` (9), `never-started` (6),
  `deferred-on-purpose` (6), `handed-to-another-agent` (3), `started-not-finished` (1).

What this does not show is in "Not measured" below. It is three sessions of one project.

## What exists already, and is reused

| existing piece | what it gives this feature |
|---|---|
| `set-glm-review` | the pipeline shape: a finder that is never a judge, a finding needs a quote, triage on Anthropic through `set-verdict`, state in the project's `.set/` |
| `set-glm-night` | the runner for jobs that can wait until night |
| the now card, the fleet header, the Discord relay board | the surfaces that are already open; no new page |
| the mandate record | the reason a session was started — the anchor a thread is compared against, and the way to start an agent on a thread |
| `set-fleet-ask --batch` | handing a thread to the project that owns it |
| `set-progress` | the mirror image: what was finished. The same sources, the opposite question |
| the handoff template | sections 1, 3 and 5 are already the list of open work |
| `set-copilot`'s `transcript-recover` | "what was said in a meeting and never reached the notes" — it owns recorded meetings; this feature takes its output, it does not read recordings again |
| the bug register and `tasks.md` | where a thread goes when somebody decides to do it |

`session-distillation` planned a `SessionEnd` hook that queues a transcript. It is not needed
here: scanning a week of transcripts by modification time takes 9 seconds.

## Proposal — a thread ledger

**A thread** is one piece of asked-for work that no trace shows finished:

```
id, project, title
origin   : session | dictation | handoff | change | request | close-record — with a pointer
quote    : the words that show the ask (verbatim; required for a model-found thread)
state    : never-started | started-not-finished | waiting-on-person |
           handed-to-another-project | deferred-on-purpose
trace    : what would show it done — a task marker, a bug id, a change name, a commit word, a file
first_seen, last_seen, seen_in (sessions)
closed   : by-trace | dropped (with a reason) | became a task or a register entry
```

**Four steps, cheapest first:**

1. **Collect — script, no model.** The six structured sources above, plus the end state of
   each person-driven session and the handoffs nobody took up. Runs in seconds, for every
   project, GLM-denied ones included. This step alone lists most of what is abandoned.
2. **Find — GLM, at night.** Sessions changed since the last run are reduced to digests and
   read per project. Each item needs an exact quote or it is dropped. GLM assigns a state and
   names a trace. It returns no verdict.
3. **Check the trace — script.** A ticked task, a register entry marked fixed, an archived
   change, a commit, a file that now exists closes the thread `by-trace`. In the probe this
   settled 5 of 10.
4. **Judge the short list — Sonnet, through `set-verdict`.** Merge the same thread seen in
   several sessions and projects, decide what is still open, write the one-line ask. Only
   what survives steps 1 to 3 reaches it.

**Where it lives.** `<project>/.set/threads/` — gitignored, per project. Nothing derived from a
project's sessions is written into set-core's repository or any committed file. A thread that
names another project is linked through the engagement ledger, which already records who
asked whom.

**What the owner sees.** A count per project in the fleet header. On the now card and once a
day on the Discord board, the few oldest and the few newest threads — capped, because a list
of 4842 open tasks is the problem and not the answer. Four actions on a thread:

- **continue** — start an agent through the fleet with the thread as its mandate: the quote,
  the trace, the handoff or change it belongs to;
- **hand over** — `set-fleet-ask --batch` to the project that owns it;
- **drop** — closed with a reason, never deleted;
- **later** — hidden until a date.

Nothing is started without a person choosing it. The ledger finds; it does not decide.

## Model routing and cost

| step | model | weekly volume on this machine |
|---|---|---|
| collect, check the trace | none | seconds |
| find, GLM-allowed trees | GLM-5.3 at night | 154 sessions, about 1.3 M digest tokens; about 4 hours of wall time one call at a time, less when sessions of a project share a call |
| find, GLM-denied trees | Sonnet at night, or step 1 only | 82 sessions, about 0.7 M digest tokens plus the harness |
| judge | Sonnet through `set-verdict` | the short list only |

For scale: the account's usage on 2026-12-05/06 was 327 M Opus and Sonnet tokens in 21 hours
(`token-usage-2026-12-06.md`). The whole finder is under 1 % of a day.

## Boundaries

- **GLM returns no verdict** and never reads a tree its project forbids (`glm_read.deny`).
- **Nothing derived from a consumer's sessions is persisted outside that project's `.set/`**,
  and nothing reaches a log: counts and shapes only.
- **A thread records what was asked, never a claim about the person.** No inferred mood, no
  priority the text does not state. The memory subsystem removed on 2026-08-22 failed on
  exactly this.
- **A thread is closed with evidence, never removed** — the bug register's rule, for the same
  reason.

## Risks, from this repository's own history

- **One more list nobody opens.** `fleet-waiting-on-you` is that. Hence the cap and the push.
- **Noise.** The removed memory subsystem injected 187 lines in 21 days and one was a fact.
  The quote rule and the trace check are the gate; if more than half of what reaches the card
  is dropped by the owner, the finder is wrong and the card should say so.
- **The ledger goes stale itself.** Step 3 runs on every pass, so a thread that was finished
  elsewhere closes without anybody touching it.
- **The same thread ten times.** A long piece of work appears in every session that touched
  it. Step 4 exists for this; it is the part most likely to need tuning.

## Not measured

- **Recall.** Nobody listed what the three sessions left open before GLM did. The probe shows
  what it finds, not what it misses.
- **Other projects, and Hungarian dictation.** The probe was three English-heavy framework
  sessions. A session that is mostly dictated speech was not tried.
- **The merge step.** No thread was followed across sessions or across projects.
- **15 of the 25 items** were not checked against the repository.
- **A second machine.** Sessions live on the machine that ran them; two people means two
  ledgers until something joins them.

## Suggested order

1. **Collect and show** — step 1 and a count in the fleet header. No model, no new risk, and
   it already answers "which handoffs and changes are lying around".
2. **Find and check** — steps 2 and 3 as a night job on GLM-allowed projects, with the quote
   rule; the result is read by the owner for a week before anything is pushed anywhere.
3. **Judge and act** — step 4, the now card rows and the four actions.
4. **Meetings and the second person** — take `transcript-recover`'s output; decide how two
   machines share a ledger.

It is a new capability, so it goes through OpenSpec; each of the four is a change of its own.

**Decided by the owner on 2026-12-06, through the question relay:**

- All four are planned now, as four OpenSpec changes, without implementation:
  `thread-ledger-collect`, `thread-ledger-find`, `thread-ledger-judge-act`,
  `thread-ledger-meetings`.
- GLM-denied trees (a third of the sessions): **Sonnet reads them at night.**
- The result goes to **the now card and the existing Discord board**; no new page.
- `session-distillation` (0 of 52) **stays a separate piece of work**; this feature does not
  touch it.

**Decided by the owner later the same day:** no shared view between two machines. The fourth
change lost its remote-ledger half and was renamed from `thread-ledger-meetings-shared` to
`thread-ledger-meetings`; each person sees the threads of their own machine.

**Changed while planning:** the ledger is kept in the user's local state directory
(`~/.local/state/set-core/threads/`), not in each project's `.set/threads/` as proposed above.
Writing into other projects' trees would depend on each of them ignoring that folder
(`thread-ledger-collect`, design D1).

## Reproduce

```bash
python3 docs/research/scripts/thread_session_scan.py 7
python3 docs/research/scripts/thread_handoff_pickup.py
python3 docs/research/scripts/thread_session_digest.py <transcript.jsonl> > digest.txt
cat docs/research/scripts/thread_finder_prompt.txt digest.txt | set-glm -p --model glm-5.3
```
