# Token usage, week of 2026-11-21 .. 2026-11-28 — measurement and optimisation plan

Asked by the owner on 2026-11-28: review the last days' token use, how the auto-answer and
the auto-clear performed, how much GLM is used, and plan how to spend less without running
out. Revised the same day after the owner's two corrections (see "Revisions" at the end).

Every figure below is a measurement with a timestamp (2026-11-28, ~18:00 local). The scan
script and its raw rows lived in the session scratchpad; the method is stated so it can be
re-run, not trusted.

## How it was measured

- **Transcripts:** every `~/.claude/projects/**/*.jsonl` modified in the last 7 days
  (3589 files, subagent transcripts included). One row per **unique `requestId`** — the
  runtime writes one line per content block, all carrying the same `usage`, so summing lines
  over-counts (B-255). Duplicates ACROSS files are negligible (6 of 57 512 request ids).
- **Weighting:** raw tokens mislead, because the kinds are priced very differently. Figures
  marked *weighted* use the API price ratios as a proxy for quota: input 1, cache read 0.1,
  cache write (1 h TTL) 2, output 5. ⚠ Whether the subscription quota weights them the same
  way is an assumption, not a measurement. GLM is weighted like Opus here, which overstates it.
- **Auto-answer:** `~/.local/share/set-core/auto-answer/decisions.jsonl`. Its forks run with
  `--no-session-persistence`, so they are **absent from the transcripts**.
- **Auto-clear:** every `.set/handoff/auto-clear.log*` under the registered trees (41 files).
- **Compactions:** `compact_boundary` records in the same transcripts.

## What the week cost

| | raw | share of weighted |
|---|---|---|
| unique requests | 54 026 | |
| cache read | **10.0 B** (`set-usage` says 19.6 B, B-255) | **58 %** |
| cache write | 249 M (+ 73 M auto-answer forks, not in transcripts) | **29 %** |
| output | 41 M | **12 %** |
| input | 23 M | 1 % |

**By model** (weighted): Opus 5.5 **71 %**, Sonnet 5.5 9 %, Haiku 5.5 6 %, GLM 6 %, Fable 4 %.

**By caller** (weighted): interactive main sessions **73 %**, their subagents **13 %**,
headless `-p` runs **13 %**. In raw tokens headless looked like 4 %; weighted it is three
times that, because **two thirds of a headless run's cost is cache WRITE** — every one-shot
run writes its whole baseline into the cache and reads it once or twice.

**By project** (weighted): the top four trees take 54 %; set-core itself is 11 %.

## Where it goes

1. **The fixed baseline.** System prompt, tool schemas, `CLAUDE.md` + rules + memory index,
   skill list, MCP instructions, deferred-tool lists. Median first-request context of an
   interactive session in a large tree is **60–106 k** (set-core 84 k).
   - **43 % of all main-session cache reads** is this baseline being re-read.
   - **45 % of all cache writes** is the first request of a transcript — a session, a
     subagent, or a headless run writing its baseline.
   - The always-loaded instruction text is 114 KB in set-core (36 KB `CLAUDE.md`, 15 KB
     global `~/.claude/CLAUDE.md`, 10 KB `MEMORY.md`, 12 KB `release-safety.md`, …) and 117 KB
     in the largest consumer tree. The global file loads in all ~3000 sessions a week.
   This is the one lever that pays on every request of every caller.
2. **Long interactive sessions.** 63 % of cache reads come from requests above 200 k. That is
   the price of implementation work holding its context, and it is not by itself a defect.
3. **Headless runs.** The largest: a digest/ledger run on Haiku starting at 188 k context
   (3.1 % weighted, 140 runs), a premise-check run on Sonnet at 72 k (2.2 %), the two
   per-message hook classifiers on Haiku at 33 k (1.5 % + 0.8 %, ~1000 runs). Each of them
   pays a baseline it mostly does not need.
4. **Effort.** The global `effortLevel` is `medium`, but every per-model entry in
   `~/.claude/settings.json` overrides it with `high` — so it is effectively always high, as the
   owner said. Measured over 3 days: on Opus/high **30 % of output is thinking** (670 output
   tokens per request); on the Haiku hook classifiers (medium) thinking is **77 %** of output.
   Output is 12 % of the weighted week, so thinking on Opus is roughly 4 % directly; its
   indirect effect (more or fewer turns) is not measured.

## Auto-clear — works; it wins against compaction since 2026-11-23

- **59 clears** in the week (41 on size, 18 on warm idle). Each logs its own payback: a
  typical one costs ~150 k input-equivalents to write the handoff and saves ~680 k within
  20 requests — **net ~+530 k each**.
- **Compaction vs clear, split by day** — the week straddles the owner's 2026-11-23 evening
  change of the Opus `autoCompactWindow` from 400 k to 550 k, and the two halves differ:
  up to 11-23 Opus compacted at ~367 k (≈ 92 % of 400 k), below the clear; **from 11-24 to
  11-28: 2 auto compactions (both 517 k) against 56 clears.** The current setting does what
  it was set for. (A first version of this page read the whole week as one and blamed the
  threshold — withdrawn, see B-256 and the revisions below.)
- **At a stop** the warm-idle trigger fires at 48 min idle, before the 1 h cache TTL lapses,
  floor 300 k. A resume after more than an hour cold-writes the context: 148 such resumes
  this week, 28 M cache write — about 3 % weighted.
- Smaller blockers seen in the log: presence `unknown` blocking a typed clear (238 passes), a
  nudge with no writer path (168), sessions excluded by `--started-after` (B-211).

## Auto-answer — useful, mostly cheap, a few avoidable forks

- **786 decisions** in 7 days, 781 by fork. 116 written, 174 closed quietly, 341
  no-decision, 88 excluded, 20 below the bar.
- Cost: 136 M cache read + 73 M cache write — the cache write alone is +29 % on top of the
  week's transcript-visible cache writes. 98 % of forks run on Opus/high (a fork follows the
  session's model, D8).
- Where a human answered too and the auto-answer had a choice: **37 of 47 agreed (79 %)**.
- ~35 forks ended `excluded` for an outward step the question text already named (send,
  publish, delete, production, pay) — refusable before the fork is paid for.

## GLM — under-used, and down for three days without anyone noticing

- 3 700 requests. 80 % is one tree's interactive GLM session; the rest is headless lanes.
- **2026-11-24 .. 11-27: `429 [1113] Insufficient balance or no resource package`**, then
  `[1302] Rate limit reached` on the 27th. Daily GLM requests fell from ~850–1080 to 12, 0, 1.
  Nothing reported it (B-257).
- Latency: `set-glm --check` time-to-first-token 10.5 s on a one-line prompt.

## How an agent gets the right effort — the mechanism, and what is set today

Documented by Claude Code (`model-config`, `settings`, `env-vars`, `sub-agents`, `skills` pages
on code.claude.com, read 2026-11-28); the precedence, highest first:

| level | where | scope |
|---|---|---|
| `CLAUDE_CODE_EFFORT_LEVEL` env | the process | everything in it — beats every flag below, so it must never be exported globally |
| `/effort` in the session | the session | until changed |
| `--effort <level>` | the command line | one session or one headless run |
| a **project's** settings `effortLevel` / `modelSettings` | `.claude/settings.json` of the tree | outranks the **user** file's `modelSettings` |
| the user's `modelSettings.<model>.effortLevel` | `~/.claude/settings.json` | the machine default per model |
| subagent frontmatter `effort:` | `.claude/agents/*.md` | that subagent (not the env) |
| skill frontmatter `effort:` | `SKILL.md` | the rest of the current turn |
| `CLAUDE_CODE_SUBAGENT_EFFORT` | env | subagents with no `effort:` of their own |

⚠ **Changing effort invalidates the prompt cache** (documented). Inside a 300 k session a switch
re-writes the whole context at the 2× price, which costs far more than the thinking it saves.
So the rule is: **effort is chosen when a context STARTS — a session, a subagent, a headless run
— and is never switched inside a large one.** Two consequences: skill-level `effort:` is for
`context: fork` skills, not for skills that run inline in a big session; and the auto-answer's
`--resume` fork keeps the session's effort, because a different one would re-write the cache it
forks from.

**What is set today (measured 2026-11-28 over the 46 non-archived registered trees):**
- **No tree sets `effortLevel`** in its own settings. Every tree inherits the machine file:
  `effortLevel: medium` at the top, overridden to `high` for Opus 5 / 5.5, Fable 5 / 5.1 / 5.2
  and GLM-5.3-flash. Sonnet and Haiku run `medium`. GLM is not in Claude Code's effort table,
  so its `high` is most likely a no-op.
- **Subagents:** the three agents set-core deploys into ~40 trees carried no `effort:` — now
  they do (code-reviewer and openspec-verifier `medium`, as before; gui-tester `low`). The
  AI+ family's devkit agents already carry `effort: high` on their reviewers — the shape
  set-core adopted.
- **Headless:** no call site in set-core, set-agent-comm, the owner's copilot project, aiplus-platform or
  set-claude-handoff passed `--effort` (grep, 2026-11-28). set-core's now do; the others are
  asked over the bus.

**The decision this leads to, per caller:**
- **Interactive seats:** the machine `high` for Opus/Fable stays — that is where the work is
  done. A tree whose work is mechanical may set its own `effortLevel` (it outranks the machine
  file); none is set without its desk measuring first.
- **Subagents:** every agent a framework deploys names its `effort:`; read-only searchers
  `low`/`medium`, reviewers `medium`/`high`.
- **Headless runs:** every call site passes `--effort` explicitly and starts LEAN (next
  section) — the machine default would otherwise give an Opus run `high`.

## Controller sessions — what actually fills them, and which lever works (measured 2026-11-28, evening)

The owner's question: long-lived controller threads get something new every ~10 minutes and
climb to 300–400 k before their first handoff — how should they be messaged better? Then:
*„mérjük le melyik működne jobban"*. Measured over the last 7 days of transcripts, on the 28
main-thread sessions that the bus woke 10 or more times: 14 706 API calls, **467 M
price-weighted tokens** (cache read 0.1, cache write 1.25, output 5; deduplicated by
`requestId`). A call is attributed to the last delivery before it.

**Counting a delivery once is not the default.** A notification appears in a transcript up to
four times: the `user` turn or the `queued_command` attachment (the real one), plus copies in
`queue-operation`, `api-request-blob`, `api-request-shape` and `prompt_snapshot`. A first pass
that matched the text counted ~3× too many subagent and Stop-hook deliveries and put the bus at
5 % of the busiest session's cost; the table below counts only `user` string turns,
`queued_command` attachments and Stop `hook_blocking_error` attachments.

| what came in before the call | deliveries | context growth | weighted cost |
|---|---:|---:|---:|
| the owner typing | 525 | 35 % | 35 % |
| a background command finishing | 336 | 23 % | 26 % |
| a subagent's result (median ~7–9 k chars) | 373 | 23 % | 19 % |
| the bus (watch exit, Stop-hook notice) | 267 | 15 % | 16 % |
| a Monitor event | 159 | 2 % | 3 % |

- **The prompt cache is not the problem.** 0 of 104 Stop-hook wakes and ~6 % of watch exits found a
  cold cache, the cold ones after 1.5 h+ of idle. A wake costs a re-read at cache price.
- **What the bus wakes a controller with** (94 parsed Stop-hook notices): REQUEST 44, ANSWER 23, FACT 19,
  QUESTION 8; 72 % from another project; 74 carried a single entry.
- **The controllers do their own checking at full context.** 4 822 of 14 706 calls (33 %) sit in runs of
  three or more read-only calls (Bash without a write pattern, Read, Grep, Glob); median run 4 calls,
  at a median context of **229 k**. Their direct cost is ~112 M (24 %).
- **Resets.** 85 compactions in these files, 83 of them on or before 2026-11-23 (auto, mostly at
  350–400 k), and a post-compaction start of ~146 k. A session started by auto-clear begins at a median
  83 k (226 files). The growth over the first 15 calls after a reset is ~22 k (re-orientation).

**Counterfactual replay of each lever** on the same calls (`sim.py` in the session scratchpad; the
model only removes or shrinks calls, it cannot see what a change would make the agent do instead):

| lever | saves (gross) | what it costs or assumes |
|---|---:|---|
| A — cap a subagent's returned result at 1.5 k chars, details to a file | **0.6–0.8 %** | the result is read ~once and the session resets soon after |
| E — FACT/ANSWER bus entries wait for the next natural turn | **0.3 %** | a bus wake is a short turn at a warm cache |
| B — a run of ≥3 read-only checks goes to a subagent, one verdict comes back | **30 %** | the subagent's own work is 59–90 M at Opus price (net **11–18 %**); with GLM doing it, the Opus saving is the full 30 %. Assumes the controller does not need the raw output; at ≥6-call runs only: 19.5 % |
| C — controller seats clear + hand off at 250 k (restart 83 k + 22 k re-orientation) | **21 %** | +110 resets in the week over 28 sessions; the precision a handoff loses is not measurable here. At 300 k: 15 %, +88. At 200 k: 26 %, +204 |
| B + C (250 k) | **41 %** | both of the above |

So the two levers that look like "messaging" (A, E) are worth under 1 % each. What works is keeping
the controller's own context small: not reading at 229 k what a fresh subagent can read at 30 k (B),
and resetting a controller sooner than an implementation session (C). The replay overstates B to the
extent the controller does need the raw output; only a live pilot measures that.

**Pilot B, started 2026-11-28 ~21:25 on the owner's choice ("B on one controller").** In the
project of the busiest controller, a `check-runner` subagent (`model: sonnet`, `effort: low`,
tools Bash/Read/Grep/Glob, a ≤1 500-char verdict, never changes anything) and a short always-loaded
rule: three or more read-only commands to find something out go to it; run them yourself only when
you need the raw text. The project's own desk installs both (engagement `e-4488c2b77949`); they take
effect at each session's next start or clear. **An instruction is not a constraint**, so the pilot
measures compliance as well as cost.

- **Baseline** (that project, 24 h to 2026-11-28 21:25, main threads): 55.0 M weighted, 1 822 calls,
  **44 %** of them in read-only runs of 3+ at a median context of ~200–300 k, subagents 0.2 M,
  0 check-runner spawns.
- **Measure after 24 h** with `python3 docs/research/scripts/controller_pilot_measure.py
  ~/.claude/projects/<slug> <from> <to>`. It counts check-runner spawns, the share of calls still in
  read-only runs, subagent cost, context, and resets. It passes if the run share falls clearly and
  main + subagent cost per call falls. It fails if spawns stay near zero (the rule is not followed)
  or the controller re-runs the checks itself after a verdict.
- **Installed 2026-11-28 21:46** (that project's commit `c39a7437`, pushed; no deploy trigger).
  The project first declined it: its standing decision says every agent starts through the
  fleet, never with the Agent tool. The owner then chose an exception for the read-only
  check-runner only, for this pilot; the project recorded it as its own decision row and checked
  the owner's answer in the asking session's transcript before installing. The 24 h window starts
  at each session's next start or clear, so measure from 2026-11-29 ~00:00.

## Four models on real set-core work (measured 2026-11-28, night)

The owner's ask: *„opus 5.5 nagyon jó mindenben csak sokat eszik... ezért kellene arra használni
amiben tényleg jó"*, *„GLM előnyben sonnet-vel szemben de mérd le"*, *„valós feladatokon amit
szoktunk is végeztetni"*, *„meg metrikák alapján a modellekhez"*. Published benchmarks did not
settle it: Anthropic's own Terminal-Bench 4.0 puts Sonnet 5.5 (70.6 %) above Opus 5.5 (66.4 %),
and GLM-5.3's published figures are on other benchmark versions, so not comparable. So the work
we actually hand out was replayed. Models: Opus 5.5, Sonnet 5.5 (both `claude -p`),
GLM-5.3-flash (`set-glm -p`), GLM-5.3 (`set-glm -p --model glm-5.3`; its runs also logged some
glm-5.3-flash calls, the provider's own small-model slot). One run per model per task, no
repetition. The scripts, raw results and diffs are kept locally in `.set/model-bench-2026-11-28/`
(gitignored, not committed).

**Code: five real fixes** (B-255 `a8b8f91b`, B-260 `3df648ee`, B-254 `e3ceeddc`, B-251
`aa3b28bc`, B-220 `b1b8542d`). Each model got the fix's parent commit, the bug-register entry
without its `state:` line, and the fix commit's test file. It was told to make the tests pass
without editing them. Graded first by those tests (`code_bench.py`, `code_results.jsonl`):

| model | green | wall median / total s | turns median | weighted tokens median | output median |
|---|---|---|---|---|---|
| Opus 5.5 | 5/5 | 87 / 717 | 13 | 110 996 | 5 080 |
| Sonnet 5.5 | 5/5 | 109 / 636 | 7 | 94 045 | 3 636 |
| GLM-5.3-flash | 5/5 | 159 / 1 446 | 15 | 173 769 | 12 320 |
| GLM-5.3 | 5/5 | 86 / 378 | 10 | 66 489 | 3 680 |

All 20 runs left the test file untouched (checked per run). Then **a blind judge** (`judge.py
code`: Opus, the four patches under shuffled letters with the injected test file stripped, the
shipped fix as reference, a read-only checkout at the parent commit) scored what the tests
cannot show:

| model | mean rank (1 = best) | correct, mean of 5 (min) | minimal, mean | root cause = shipped fix |
|---|---|---|---|---|
| Opus 5.5 | **1.6** | **8.6** (7) | 7.6 | 5/5 |
| Sonnet 5.5 | 2.6 | 8.0 (7) | 7.4 | 5/5 |
| GLM-5.3-flash | 2.8 | 7.4 (6) | 7.4 | 4/5 |
| GLM-5.3 | 3.0 | 7.4 (5) | **8.4** | 4/5 |

What the judge found that the tests did not:
- **GLM-5.3, B-255:** dedupes within one file only. A request repeated in another transcript
  (a resumed session, a subagent file) is still counted twice: a real miss behind a green
  test.
- **GLM-5.3-flash, B-260:** the session-id match wins over the bus's own `self`, the reverse of
  the rule the register's "fixed when" names.
- **Sonnet, B-251:** an all-answered rule instead of any-answered. Different behaviour for
  partly answered multi-question calls.
  (These two and the GLM-5.3 one were checked by hand in the patches: `seen_requests = set()`
  sits inside the per-file loop; the pending check is `all(...)`.)
- **Opus:** largest diffs on B-255 (87+/40−, a refactor into three helpers), but the most
  robust handling on B-220 and B-255.

Caveats, all binding on how far this goes: one run each, five tasks. The judge is Opus, and a
blinded judge can still recognise its own style, so Opus's lead in quality is the least trusted
number here. The weighting prices GLM like Anthropic, which says nothing about GLM's actual
cost (a package with a credit window, see B-257).

**Investigation: four real read-only subagent tasks** taken from this repo's transcripts (three
`openspec-verifier` runs, one codebase survey). Each was replayed at the commit it originally ran
on, read-only tools only (`inv_bench.py`). No run changed a file and none timed out:

| model | wall median / total s | turns median | weighted tokens median | output median |
|---|---|---|---|---|
| Opus 5.5 | 185 / 844 | 22 | 248 603 | 13 711 |
| Sonnet 5.5 | 135 / 500 | 20.5 | 244 180 | 14 933 |
| GLM-5.3-flash | 249 / 983 | 39.5 | 223 909 | 11 640 |
| GLM-5.3 | 183 / 731 | 32.5 | 172 430 | 9 228 |

Quality: a blind judge (`judge.py inv`: Opus, the four model reports plus the original report as a
fifth candidate, shuffled letters, a read-only checkout at the task's commit, at least three
claims spot-checked per report):

| candidate | mean rank (1 = best) | correct | complete | actionable | false claims found |
|---|---|---|---|---|---|
| Sonnet 5.5 | **1.25** | **8.75** | **9.0** | **9.0** | **2** |
| Opus 5.5 | 2.0 | 7.75 | 7.5 | 8.0 | 7 |
| the original report | 3.75 | 5.5 | 5.25 | 5.25 | 11 |
| GLM-5.3 | 4.0 | 6.75 | 5.5 | 6.0 | 6 |
| GLM-5.3-flash | 4.0 | 6.25 | 6.25 | 6.25 | 9 |

- **The GLM failure is in the PASS direction.** On the one verify task where the change could
  not be archived, both GLMs reported `VERIFY_RESULT: PASS`, `CRITICAL_COUNT: 0`; Opus and Sonnet
  reported FAIL with one critical. GLM-5.3-flash also claimed the web tests ran in a checkout
  with no `node_modules`. (The verdict lines were checked by hand in the reports.)
- **Opus invents line numbers more than Sonnet:** e.g. `cache_heat.py:273` in a 261-line file
  (checked: `git show <rev>:…cache_heat.py | wc -l` → 261). Sonnet found the two real gaps
  nobody else did on two of the four tasks.
- The original reports (whatever model ran them at the time) came last but one. Re-running a
  verifier is cheap compared with trusting a weak one.

### What follows: which model for what (APPROVED by the owner 2026-11-28 ~23:55, „Mehet így")

Shipped as the deployed core rule `templates/core/rules/model-routing.md` (set-core's own copy in
`.claude/rules/`; consumers get it as `set-model-routing.md` at their next `set-project init`,
checked with a dry-run on a scratch repo: "Would deploy 11 core rule(s)"). set-core's own
`code-reviewer` and `openspec-verifier` already ran on `sonnet`, so nothing changed there.
**One consequence the table does not show by itself:** a session on GLM maps every alias to GLM
(`ANTHROPIC_DEFAULT_SONNET_MODEL`, `lib/set_orch/providers/config.py:148`), so a GLM desk's
`model: sonnet` verifier runs on GLM too. That belongs to the GLM-desk lane and was handed to it.
Pushing the 19 rollout trees that carry other sessions' commits: left to each tree's desk
(owner, same answer).

| work | model | why (rows above) |
|---|---|---|
| read-only verify, review, codebase survey subagents | **Sonnet** | best in all four tasks' ranking (1.25), fewest false claims, 40 % less wall time than Opus at the same token volume |
| gates that return PASS/FAIL (spec verify, review verdicts) | **Sonnet or Opus — never GLM** | GLM failed open: PASS on an unarchivable change |
| bounded fix with a test that defines "done" | **GLM-5.3**, then a Sonnet diff review | cheapest (66 k weighted, 378 s total) and 5/5 green, but 1/5 a partial fix behind a green test (B-255) — the review is what catches that |
| hard, cross-cutting fix; design; the interactive controller | **Opus** | best fix quality (8.6, rank 1.6), most robust on the hardest task (B-220) |
| GLM-5.3-flash | not for code or investigation | dominated by GLM-5.3: 2.6× the tokens and 3.8× the wall time on code, no better quality |
| GLM out of credit (B-257) | fall back to **Sonnet** | the credit window is already measured; a call site moves to GLM only with this fallback (plan step 7) |
| AI+ family customer content | **never GLM** | that family's own rule |

The owner's preference was GLM over Sonnet, *if the measurement allows*. It allows it for
bounded implementation with a test and a reviewer. It does not allow it for anything that
returns a verdict. Limits on the GLM side: GLM-5.3 (non-flash) runs ~4 in parallel per the
owner, so it suits the per-task lane, not a fan-out. The set-* desks moved to GLM-5.3-flash
this evening belong to another session's lane (check due 2026-12-05); these numbers were sent
there.

### The first night on GLM desks, reviewed (2026-11-29) — coding goes back to Opus/Sonnet

The owner, before the result: *„ha elbuknak a glm kodok akkor visszatesszük őket csak reviewra meg
kutatási feldatokra kodolasra meg csak opus és sonent."* The set-core, set-agent-comm and
set-claude-handoff desks had run on GLM since the evening of 2026-11-28. Their commits carry the
trailer `Claude Code <noreply@anthropic.com>`, with no model name; the shas match the GLM-model
transcripts. Each of the 14 code commits got one independent Sonnet review in a scratch
worktree at HEAD (`glm_night_review.py`; the review checks claims vs. delivery, fail direction,
tests with the commit locally reverted, and later changes):

| verdict | count | commits |
|---|---|---|
| defect | 5 | set-core `af27a910`, `1b339ff3`, `129495fe`, `20828d7a`; set-agent-comm `6ee45c4` |
| minor issues | 8 | set-core `87c68ace`, `287c6095`, `ccecfd1e`, `76391b55`, `7a68c7e6`, `655961e0`; set-claude-handoff `ffcbaaa`, `15945c9` |
| sound | 1 | set-claude-handoff `87b28ce` |

**5 of the 14 were fail-open**, three of them in guards: the permission auto-allow floor (B-282;
re-measured: `outward_hits()` is empty for an MCP mail send, a GitHub push and a Stripe payment),
the agent push leak gate (B-283), and the stop-mark escape and armed-floor override in
set-claude-handoff. Two "closed" bugs were not fixed on the production path (B-284, B-285), and one
register entry was deleted rather than closed. Almost every commit's own tests failed without it,
so the tests were real; what failed is the part the tests did not drive. That is the same pattern
as B-255 in the benchmark, at a much higher rate. The permission verdict pass was switched off the
same morning (nothing had been auto-allowed).

**Decision (the owner's condition, met):** coding on the set-* desks goes back to Opus/Sonnet. GLM keeps
bulk, mechanical steps whose output a command or Claude checks (gathering, condensing, scans,
first drafts, test vectors). This session's objection is on the record: the benchmark ranks GLM
LAST on review and investigation, and it failed open on verdicts. So "review" is not a GLM
seat either, and the routing rule keeps verdicts on Sonnet/Opus. The studio was told the same
by the owner directly.

## The plan, in order — reviewed 2026-11-28

Status after the review: ✅ done, ▶ next, ⏸ needs the owner or another desk.

1. ✅ **Make the gauge true (B-255)** — `a8b8f91b`. Still open: a price-weighted view in
   `set-usage`, so the weekly re-measure is one command.
2. ⏸ **Auto-clear: keep the settings, fix the blockers.** 400 k trigger, 550 k Opus window,
   300 k stop floor stay. The blocked passes (presence `unknown`, no writer path,
   `--started-after`) belong to the handoff package — handed to its desk.
3. ✅ (set-core) / ⏸ (the rest) **Headless runs start lean** — moved up from 4th: it is the
   biggest measured lever per call. Measured on set-core's haiku wait classifier, 5 messages ×
   4 runs: the default start read ~40 000 tokens and was **wrong 6 of 20**; the lean start
   (`--strict-mcp-config --tools "" --setting-sources "" --system-prompt …`) read ~920 and was
   **right 20 of 20**, at 1/45 of the price. set-core's classifier, suggester and GLM triage
   ship it (`e69509fe`; the triage call fell from 17 233 to 2 821 input tokens).
   set-agent-comm's two hook classifiers (~1000 runs a week; done in `41dce9c`, 42/42 on a new
   corpus either way, ~35x cheaper), the owner's copilot project's runs (~8 % of the
   weighted week, the largest starting at ~188 k), aiplus-platform's kit and the handoff
   package's autopilot judge are asked over the bus. Each desk measures its own corpus before
   trusting the lean start — the accuracy gain is set-core's measurement, not theirs.
4. ✅ (set-core) **Effort per purpose** — per the section above. Interactive seats are not
   lowered without a before/after measurement of output per request and turn count.
5. ✅ **Cut the interactive baseline** — done 2026-11-28 on the owner's approval („mehet mind de
   csak ha ellenorizted duplán tényleg nem kell"), each part checked first. Moved, verbatim: the
   global file's email procedure into a user-level email skill and its superseded-rule
   history into `~/.claude/CLAUDE-history.md`; six historic blocks of set-core's `CLAUDE.md` into
   `docs/history/claude-md-moved-2026-11-28.md`; 31 `MEMORY.md` pointers about the dormant engine
   into an archive index. Deleted: `.claude/rules/sentinel-autonomy.md` (retired from every
   consumer on 2026-11-23, `6f617c3f`; its one live line is in `capability-guide.md`).
   **Measured start context** (`claude -p` on Opus 5.5, "Reply OK"): set-core **75 757 → 69 086**
   (−8.8 %); an empty directory 42 233 → 40 541. The ~30 k estimate was too high: most of the
   remaining baseline is the harness, not the instruction files. Decomposed in an empty
   directory: MCP servers **~8.1 k** (`--strict-mcp-config` → 32 458), the skill list **~6.3 k**
   (`--disable-slash-commands` → 34 274), both off 26 191, no settings files at all 18 655.
   ⏸ The next ~14 k per session is the claude.ai connectors and the ~45 user skills (about 20 of
   them Cloudflare's) — account and machine settings, the owner's call.
   **What the ~14 k is used for — measured over 30 days of transcripts (14 188 files), tool calls
   and Skill calls counted, nothing changed:**
   - MCP servers by call count: claude-in-chrome 12 076 (29 trees), agent-comm 301, Exa 157,
     Google Drive 104, Gmail 27, devauth 22, rackforest 17, Claude Docs 10 (3 trees), Google
     Calendar 10 (1 tree, last 11-18), the website-studio connector 6 (1 tree, last 11-06), the
     WPC test connector **0**. The two single-tree connectors and the unused one load their
     instructions and tool names into every session on the machine.
   - User skills: the ~19 Cloudflare skills are already `off` in `skillOverrides` and do not load.
     Of the listed plugin skills, the synced `anthropic-skills` set was used for chrome-browser
     (32), docs (3) and built-in-browser (2); docx, pptx, xlsx, pdf, deep-research, morning,
     import-memory, skill-creator and computer-use **0** in 30 days. The `aiplus:check` /
     `aiplus:meeting` plugin skills: 0. Four dated `.bak` folders under `~/.claude/skills` hold
     only `SKILL.md.bak` and do not load.
   - What can be turned off is account-level (claude.ai connectors) or a plugin choice — the
     owner's call; whether Claude Code can scope a claude.ai connector to one tree is not
     verified here.
6. ✅ **Make provider failure visible (B-257)** — `3e3883f8`: watchdog probe `provider-refusal`
   (every 10 min, last hour; `[1113]` is a fail at once). Run over the past week it finds the
   GLM outage of 11-24..27. Still open: a stored history of the GLM credit window, and logging
   an Anthropic fallback at GLM call sites.
7. ✅ (routing rule) / ⏸ (GLM fallback in code) **Route bounded work to GLM, with a fallback** —
   measured and approved 2026-11-28 night (section "Four models on real set-core work"): read-only
   and verdict work to Sonnet, never GLM on a verdict, GLM-5.3 for test-bounded fixes with a
   review. Original wording: read-only search subagents to Sonnet or
   GLM, a GLM pre-pass before an auto-answer fork. The review adds a precondition: GLM ran out
   of credit for three days this week, so a call site moves only together with a fallback that
   reads the credit window the poller already measures.
8. ✗ **Dropped: refusing outward-step questions before the auto-answer fork.** The exclusion
   reads the CHOSEN answer (owner's decision 2026-11-24: block only when the chosen answer is
   itself the outward step), and the choice exists only after the fork. A pre-fork filter would
   either override that decision or save ~35 forks ≈ 7 M tokens a week (~0.4 %).
7b. ✅ **Wakes and desks** (evening, change `fleet-ask-fact` + `fleet-ask-batch`): a report
   or a notice now goes as a FACT that starts nothing, and a closer goes as `--quiet` (wakes
   nobody; set-agent-comm f33777f). Requests that can wait are batched (`--batch`, one desk per
   project per batch). A raw notice fan-out of 5+ rooms is held. Measured effect on the past 7
   days: the fan-out hold catches the 12 broadcast desk starts, and batching saves ~11 % of cold
   starts (`openspec/changes/archive/2026-11-28-fleet-ask-fact/measurements.md` M8–M10). Desks are ~8 % of the
   week, and 88 of 108 cold starts did real work.
7c. ✅ (set-core) / ⏸ (consumer rollout, other desks) **Start load: lazy rules.** `paths:`
   frontmatter loads a rule only on a matching Read. `globs:` is ignored (B-261: the six web
   rules cost +15 k tokens per web-consumer session). set-core 62 k → 58 k. The consumer side
   lands at each tree's next `set-project init` (waits on the owner's go). The AI+ family rules
   (~14 k tokens in 14 repos) and studio's own rules were asked of their desks (batched).
7d. ✅ **Guard against regrowth** (owner, same evening: the clean-up must not grow back):
   `set-doctor` reports a `start-load` line for every project. It warns on a rule scoped with
   `globs:`, and on always-loaded instructions over `doctor_start_load_budget_chars` (default
   80 000 chars). The first run flagged 15 projects over budget, mostly the AI+ family (its
   rules are on that desk's board) and one client tree with an edited `globs:` rule.
   `rule-hygiene` (path-scoped, deployed at init) teaches the habits when an agent edits
   instructions. The fix for a warning is the source, never a higher budget.
9. ✅ **Re-measure in one week** with the same method, weighted — done 2026-12-06, with a replay
   of reset thresholds: [`token-usage-2026-12-06.md`](token-usage-2026-12-06.md).

What the review removed: an auto-answer pre-check at a lower effort ON THE FORK (it would
re-write the forked cache), and any global env export of an effort level (it would beat every
per-run flag).

## Revisions

- **2026-11-28, first correction by the owner** (*„szerinted van ertelme 250 ezernek? főleg ha
  60-120k az init? nem hiszem. 300k már jobban hangzik de implementációsoknál kellene a
  400-500k mint most. a gond akkor van ha megall. gondold ujra."*). The first version proposed a 250 k size trigger from a crude
  replay. Withdrawn: with a 60–120 k baseline it leaves an implementation session ~150 k of
  room, and the replay assumed clears land mid-work, which is exactly what must not happen.
  The defect underneath was mis-located: it is not that the threshold is too high but that
  compaction runs at ~367 k, below it.
- **Same day, second correction** (*„effort is mindig magas jelenleg, nics allitva"*): added
  the effort measurement and step 5.
- **Same day, third correction, found by this session:** the 367 k compaction cluster was
  pre-2026-11-23, from the old 400 k window. The "⅔ of the window" inference built on it was
  wrong; the Opus window was raised to 800 000 on the owner's approval and reverted to 550 000
  minutes later. Step 2 now keeps the settings as they are.
- **Same day, found while revising:** the first version ranked by raw tokens. Weighted by
  price, cache write is 29 % of the week and headless runs are 13 %, not 4 %. Steps 4–5 follow
  from that.
