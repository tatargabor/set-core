# Claude practices review — our scaffold against Anthropic's current guidance (2026-11-28)

Asked by the owner on 2026-11-28 (dictated): collect Anthropic's latest recommendations and
descriptions with GLM to keep it cheap, Opus only steering. Then compare them with how the
scaffold, the fleet, the bus and the AI+ family actually work. Should there be more or fewer
agents, hooks or gates? What would make planning, implementation and verification better?

Companion to [`token-usage-2026-11-28.md`](token-usage-2026-11-28.md), which measured the same
day's cost side. This page does not repeat that page's plan, and it does not re-open what that
page settled (auto-clear thresholds, lean headless starts, `paths:` rules in set-core).

## How it was done, and what it cost

- **Sources.** 45 pages of code.claude.com/docs were fetched as Markdown via `llms.txt`. They
  cover the workflow, context, memory, skills, subagents, agent teams, agent view, workflows,
  hooks, permissions, auto mode, sandbox, model config, headless, scheduling, worktrees,
  cross-session messaging, channels, review, plugins, evals and monitoring. The source set also
  includes the changelog for 2.1.286–2.1.332 (2026-09-30 .. 11-25) and 22 Anthropic engineering
  posts from 2024-12 to 2026-10, converted to text. Fetching needed no model; it was plain `curl`.
- **Digest.** Five headless GLM-5.3-flash runs, each reading one group in full:
  `--strict-mcp-config --setting-sources "" --disable-slash-commands --tools Read,Glob,Grep`,
  at most three at a time, under `nice`/`ionice`. They took 4–6 minutes each and produced
  ~194 KB of digest in total. GLM input was 0.9 M tokens plus 4.7 M cache read.
- **Private trees were not sent to GLM.** The AI+ repos were inventoried by one Sonnet Explore
  subagent (74 k tokens). GLM is an external service.
- **Verification.** The digests are a model's reading. Every claim this page rests on was
  grepped back in the downloaded source text: 20 of 20 were found verbatim. The two
  hook behaviours that matter most were reproduced on this machine (below).

## What we already do that the guidance endorses

These are not suggestions. They are confirmation that the existing shape is right, so it is not
"improved" away.

| Our mechanism | The guidance it matches |
|---|---|
| OpenSpec proposal → design → tasks → apply → verify | "explore → plan → code → commit"; plan first so the plan survives compaction (best-practices, large-codebases) |
| Separate reviewers: the AI+ plan-breaker/plan-checker, code/security/test reviewers, the spec verifier | "tuning a standalone evaluator to be skeptical turns out to be far more tractable than making a generator critical of its own work" (harness-design); "A fresh reviewer does help, because it hasn't seen your reasoning" (best-practices) |
| The AI+ apply-cycle: one task group per fresh headless run, gates, commit, stop on anything odd | initializer/coding split, "one feature at a time", leave a clean state, commit each unit (effective-harnesses) |
| Handoff files + auto-clear instead of compaction | progress file as "portable long-term memory"; "While compaction preserves continuity, it doesn't give the agent a clean slate" (long-running-claude, harness-design) |
| Evidence discipline: a claim carries its command and output | the **verification loop** — "without one, the only thing deciding the agent is finished is the agent itself" (glossary) |
| Lean headless starts, `paths:` rules, the trimmed baseline | "the smallest possible set of high-signal tokens"; CLAUDE.md "under 200 lines"; `paths:` for part-of-tree rules (context-engineering, memory) |
| Leak scan as a `PreToolUse` hook and as git hooks | "Enforce the rules that can't have exceptions" with hooks, not prose (best-practices) |
| The bus doorbell through the native messaging socket | the documented `CLAUDE_CODE_MESSAGING_SOCKET` inbox (cross-session-messaging) |

## Findings measured in our setup

### F1 — the gates fail open (B-270, new)

The hooks reference: *"On most events, when a hook fails or times out, Claude Code still carries
out the action. A policy hook with a wrong path or a crashing script then lets everything
through."* The fix is `"onFailure": "block"` (v2.1.295+). **No hook we deploy sets it.**
`grep onFailure` returns 0 in set-core, in the AI+ umbrella and two products, and in the devkit
plugin's `hooks.json`.

Reproduced on 2.1.332: a `PreToolUse` `Bash` hook whose command does not exist, asked to
`touch marker.txt`. Unset → the command ran. `onFailure: "block"` → it was blocked. The fail
direction is **pass**, and it is silent. The git hooks are the second layer, but they are skipped
by `-c core.hooksPath=` and by the `/ship` watch, which the docs say pushes with
`git -c core.hooksPath=/dev/null push`.

### F2 — the wait detector cannot see background work (B-220, recurred)

It re-asked on the phone again in this session while GLM workers ran in the background. The
Stop hook payload carries `background_tasks`, documented as there *"to distinguish 'session is
done' from 'session is paused waiting for background work'"*. `set-hook-wait-detect` does not
read it. The devkit's `keep-going` hook already checks for background tasks, so the pattern
exists in the family.

### F3 — every Opus 5.5 seat runs `high`; Anthropic says start at `medium`

model-config: *"Opus 5.5 at `medium` matches or exceeds Opus 5 at `high` on coding and
knowledge-work evaluations … When you move from Opus 5 to Opus 5.5, start at `medium`."* The
machine file sets `modelSettings.claude-opus-5-5.effortLevel: high`, and no tree overrides it.
The token page measured that 30 % of Opus output is thinking. It also decided not to lower
interactive seats without a before/after measurement. This finding is the reason to run that
measurement now, not a reason to skip it (see R5).

*Corrected 2026-11-29 (B-292):* measured that day, the machine file has no `claude-opus-5-5` key: top-level `effortLevel: medium`, `high` only for `claude-opus-5` and `claude-fable-5`. An Opus 5.5 session's transcript records `effort: medium`. Opus 5.5 seats run `medium`, not `high`.

### F4 — 22 of 46 open set-core changes are finished or nearly finished

Counted from `tasks.md` checkboxes: 3 have every task ticked, 19 have one or two left, and
3 have no tasks at all (the `retire-*` / `profile-layer-decision` shells). CLAUDE.md already
names "adding changes without archiving them" as a real failure mode here. The guidance's
version is "work one feature at a time" and a done flag that only a check can set
(effective-harnesses). An almost-done change reads as done on every surface that does not
count its last box.

### F5 — the AI+ family loads ~76–79 KB of rules unconditionally in every session

The Explore inventory found 16–17 rule files per AI+ repo (~76–79 KB), and **none uses
`paths:`**. The token page measured the family rules at ~14 k tokens per session, across 14
repos. This is the same lever as
B-261. That bug was rolled out to the web consumers, but the family's own rules were only
asked of their desks (token page, step 7c). The repo-level CLAUDE.md files are small
(2.5–4 KB). The weight is all in `.claude/rules/`.

### F6 — hooks spawn processes on every tool call, with no `if` filter

set-core's `.claude/settings.json` has no `if` field anywhere. Two kinds of hook run on every
tool call of every session: the bus heartbeat (matcher `*` / none) and, in AI+ trees, the
`keep-going` post hook (matcher `*`). The `if` field (permission-rule syntax, e.g.
`Bash(git *)`) "narrows hooks and avoids process spawn". The latency cost per call was **not
measured**; `claude --debug-file` prints per-hook milliseconds and is the way to measure it.

### Checked and not a defect

- **The bus's 29 KB SessionStart output.** It is mostly `watchPaths`. The model receives
  2 076 characters of `additionalContext`, well under the 10 000-character cap, so nothing is
  truncated.
- **Handoff hooks declared twice in AI+ trees**, once by the repo and once by the plugin. Across
  14 clear/compact events (2026-11-13..19) the handoff was injected once per event. It is still
  worth tidying, because two declarations of one behaviour drift apart.

## The owner's questions, answered

**More agents or fewer?** About the same number, briefed better. The docs retire "subagents to
protect your context window" and "delegate to a subagent for a better answer". What remains:
parallel work, noisy output kept out of the main thread, and independent review. Multi-agent
work costs ~15× the tokens of chat (multi-agent-research). Agent teams cost ~7× (costs).
"Three focused teammates often outperform five scattered ones" (agent-teams). What does pay:
every delegation carries **an objective, an output format, tool/source guidance and task
boundaries**, and results come back as **file references**, not pasted content. Both are cheap
to add to `set-fleet-ask` requests and subagent briefs.

**More hooks?** Not more. The existing ones need to be stronger and narrower. The one hook the
guidance asks for that we mostly lack is a **project "done" check**: a `Stop` hook (or `/goal`)
that runs the tree's own test/typecheck and blocks with the output on failure. The docs call
this the main lever for unattended work, and the example is `"pnpm tsc --noEmit 1>&2 ||
exit 2"`. It is also the guidance's answer to "keep going": *"lines like that are more likely
to cause over-work than fix a stall. Giving Claude a check to pass is different."* The devkit's
`keep-going` already stops on background work and on declared `NEED INPUT:`/`ALL DONE:`.
Conditioning its "continue" on a failing check, rather than on the absence of a reason to stop,
is the measured way to test that line. It is an owner rule (2026-09-21), so the owner decides.
**Owner, 2026-11-29: „Később".** `keep-going` stays as it is for now.

**More gates?** Not more in number. The existing ones need to be closed:
- fail-closed (`onFailure: "block"`, F1);
- a server-side copy of the leak scan. In the AI+ family the leak scan runs only in local git
  hooks, and only aiplus-platform tracks its hooks in the repository. A CI job running
  `set-leakscan` on the pushed range is the one layer that `core.hooksPath` and `/ship` cannot
  skip;
- *"Every hook and deny rule will occasionally fire when it shouldn't, and someone has to
  maintain each one"*: a new gate only for a zero-exception rule.

## Recommendations, in order

✅ ready to do · 📏 measure first · ⏸ owner's call

1. ✅ **`onFailure: "block"` on every policy hook we deploy**: leak scan, checkout guard, and the
   devkit guards that block. Relay, heartbeat and board hooks stay unset. B-270 has the test.
   **Done in set-core's own tree (`b1b8542d`).** Other trees first need a shim that fails
   closed only for commit/push. Otherwise a clone with no set-core installed would have every
   Bash call refused (B-270).
2. ✅ **The wait detector reads `background_tasks`** from the Stop payload (B-220). **Done
   (`b1b8542d`).** The test fails on HEAD and passes with the fix, and the live payload was
   checked on 2.1.332.
3. ✅ **Close or archive the 22 near-done changes**: finish the last box, or move it to the bug
   register and archive. A sweep, not new work. **Started 2026-11-28:** `fleet-watchdog` is
   archived (`fc2910a1`). `fleet-relay-teach` is not archivable yet: its MODIFIED block would
   drop three scenarios that the main spec gained since. `fleet-tab-cache-heat` is not
   archivable either: it MODIFIES a spec that does not exist yet. In the 19 changes with one or
   two boxes left, nearly every open box is a live or owner acceptance step that was
   deliberately left unticked ("NOT EXERCISED, and left open rather than ticked"). Ticking them
   would be a false claim. Each one needs its step run, or its item moved to the register, by
   the session that owns the line of work.
4. ⏸ **The AI+ family rules get `paths:`** where a rule is about part of the tree. This is
   `migrate-rule-scope`'s job, done by the family's desks. The context-window page warns that a
   rule which must survive compaction should stay unscoped.
   **Owner, 2026-11-29 (question relay): „Mehet".** It was already on the family board as
   `p-rules-start-load` (aiplus-platform `dc8e4f6`), held for review. The go was passed on,
   batched: engagement `e-f7bd44772247`.
5. 📏 **Opus 5.5 `medium` vs `high` on real desk work.** For each arm, take output tokens per
   request, turns per finished task and gate pass rate over a week of one desk, at one effort
   per seat start (a mid-session switch rewrites the cache). Lower the machine default only if
   `medium` holds.
   **Owner, 2026-11-29: „Maradjon high".** The default stays `high`, and no A/B run is
   scheduled.
   **Superseded 2026-11-29 (B-292):** Opus 5.5 was measured at `medium`, not `high`, and the
   owner chose to keep `medium`.
6. 📏 **A `Stop`-hook done check in the trees that have a fast typecheck/test**, with `async:
   true` + `asyncRewake` for slow suites. Measure false blocks before rolling it out (the cap is
   8 consecutive blocks, `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`).
7. 📏 **`if` filters on the git-only Bash hooks**, and a `--debug-file` measurement of what the
   `*`-matcher hooks cost per tool call.
8. ⏸ **A CI leak-scan job** in each repo whose leak scan runs only in local hooks.
   **Owner, 2026-11-29: „Később".** Parked, still open.
9. ✅ **Delegation briefs carry objective, output format, tools/sources, boundaries; results
   come back as paths.** These are a guidance line in the agent-comm skill and in the
   framework's subagent briefs.
10. 📏 **Auto-clear can read the resume-time fields** `prompt_cache_likely_expired` and
    `estimated_cache_write_usd` (SessionStart on resume/fork). These turn its payback estimate
    into the harness's own number.
11. 📏 **GLM for bounded reading and digest work, as done here.** Five runs read about 2.4 MB of
    documentation for one review, and a 20-of-20 grep-back found no invented claim. Plan reviews
    already run on GLM in the AI+ family. The precondition from the token page stands: a call
    site moves only together with a fallback. *(Corrected the same evening: the "three days out
    of credit" claim was one tree's own stale credential, not the GLM account. See B-257.)*
    **Done for desks, 2026-11-28 evening** (owner: *„set-* repók desk-jei GLM-re"*). The
    measurement behind it, weighted, from 12:00: Opus 71.8 %, Sonnet 20.3 %, Haiku 4.5 %, GLM
    3.4 %. Interactive Opus main sessions were 58 % of that. The two heaviest AI+ trees handle
    customer content, where the family rule forbids GLM, so their plan reviewers ran on Opus by
    design, not by misrouting. `~/.config/set-core/providers.json` → `projects` now sends
    set-core, set-agent-comm and set-claude-handoff to `glm` (backup
    `providers.json.bak-20261128-glmdesks`). `resolve(project=…)` and the running dashboard's
    `/api/fleet/providers?project=set-core` both answer `glm / glm-5.3-flash`, and an AI+ tree
    still answers `anthropic / opus`. It takes effect for fleet-started desks
    (`ownerd.py`, the start path resolves with `project`). A resumed agent keeps the provider it
    was recorded on. The fallback is the watchdog's `provider-refusal` probe (B-257).

## What the guidance says NOT to do, which applies to us

- **Do not rebuild the dormant orchestration engine by hand.** For parallel worktree work the
  runtime now has dynamic workflows (a script holds the plan, resumable, up to 1 000 agents),
  `/batch` (5–30 units, each in its own worktree), agent view (`claude agents --json` is "the
  supported way to read session state from outside Claude Code") and `isolation: worktree`
  subagents. Coding parallelises worse than research: *"LLM agents are not yet great at
  coordinating and delegating to other agents in real time"*.
- **Do not add emphasis to rules that keep being missed.** *"If you keep adding emphasis to a
  `CLAUDE.md` line and Claude still misses it, that's a sign the line belongs in a hook."*
  set-core's own `CLAUDE.md` is 30 KB and 443 lines (after today's trim), more than twice the recommended 200 lines. `/doctor
  prompt-audit` finds outdated and conflicting instructions, and it is the cheap first pass
  before any further trim.
- **Do not let the auto-answer take the owner's real judgment calls.** An RCT with professional
  analysts found that they followed the agent's lean 86 % of the time, unknowingly
  (agents-judgment-calls). The auto-answer's existing exclusions for outward steps are the right
  shape. Questions that are genuinely the owner's preference belong on the phone.

## Re-check

Every source is in the list above, by URL. The digests and the doc copies lived in the session
scratchpad. To re-run, fetch `https://code.claude.com/docs/llms.txt`, curl the `.md` pages, and
grep the quoted sentences. A quote that no longer greps means the guidance moved, and this page
is stale on that point.

## Follow-up check — GLM desks, due 2026-12-05

Recorded at the owner's request (*„vedd fel hogy ellenorizni kell majd hogy teljesit"*). The
set-* desks moved to GLM on 2026-11-28 evening. Whether GLM *performs* there is not known yet,
only that the routing resolves. Check it after one week, against the set-* desks' own Opus
week before (2026-11-21..28):

| question | how to measure | passes when |
|---|---|---|
| Did the desks actually run on GLM? | the transcripts of the three trees, unique `requestId`, `message.model` | GLM is the large majority of those trees' desk requests |
| Did they finish their requests? | `~/.local/state/set-core/fleet-engagements.json` joined with the bus replies: answered, escalated, abandoned | the answered share is not lower than the Opus week |
| Was the work right? | commits from GLM desks later reverted or fixed by another session; gate failures (leak scan, tests) in their runs; owner corrections on the channel | no more than the Opus week, and no leak-scan or test regression shipped |
| Did GLM fail quietly? | watchdog `provider-refusal` findings; `[1113]`/`[1302]` in the transcripts | every outage was reported within the probe's 10 minutes |
| What did it save? | the weighted Opus share of the three trees, before vs after (same method as the token page) | a measurable drop |

If a row fails, the remedy is narrower than a revert. Keep GLM for the request kinds that
passed (facts, docs, bounded fixes) and send the rest back to Opus. The per-project override is
in `~/.config/set-core/providers.json`, and its backup is `providers.json.bak-20261128-glmdesks`.
Append the result here, dated.

### 2026-11-29 — two changes before the check, from the four-model benchmark

The benchmark (`docs/research/token-usage-2026-11-28.md`, section "Four models on real set-core
work") came in before this check was due. It changed two things on the desks:

- **Model: `glm-5.3-flash` → `glm-5.3`** for the three desks (`projects.<name>.model` in
  `providers.json`, backup `providers.json.bak-20261129-glm53desks`). On five real fixes, flash was
  5/5 green but used 2.6× the tokens and 3.8× the wall time of glm-5.3, with no better quality.
  Only the project override changed. The provider's own default and its alias map (every alias →
  flash) are machine-wide and stay as they are, so a desk's `model: sonnet` subagent still runs on
  flash. Verified: `/api/fleet/providers?project=set-core` → `glm-5.3`, `model` from `project`.
- **Verdicts leave the desk:** both GLMs said PASS on a change that could not be archived. A GLM
  desk now gets its verify or review from `set-verdict <agent> "<prompt>"`, which runs on Anthropic
  `sonnet` (change `verdict-on-anthropic`, `fa6ae3ec`). The owner-approved routing rule names it.
  Live from a GLM-env shell: answered by `claude-sonnet-5-5`.

Add one row to the 2026-12-05 check: **did the desks' verdicts come from `set-verdict`?** Measure
it by `set-verdict` runs (its `anthropic: sonnet` describe line). **Not** by Sonnet `requestId`s or
`message.model` in those trees' transcripts: since 2026-11-28 23:56, a GLM desk's subagents are
*recorded* as `claude-sonnet-5-5` while the GLM endpoint answers them (B-272) against the `openspec-verifier` / `code-reviewer` subagent runs inside GLM desk
transcripts. It passes when no verdict that led to an archive or a merge came from a GLM model.

### 2026-11-29 — the check came early: coding on the desks goes back to Anthropic

The owner set the condition beforehand: *„ha elbuknak a glm kodok akkor visszatesszük őket csak
reviewra meg kutatási feldatokra kodolasra meg csak opus és sonent."* It was met before 12-05. One
independent Sonnet review per commit of the first GLM night found 5 of 14 code commits defective,
5 of them fail-open (`docs/research/token-usage-2026-11-28.md`, section "The first night on GLM
desks, reviewed"; register B-282..B-285). So the "Was the work right?" row failed, and the
remedy above applies at its narrow end.

- **Done:** the three `projects` overrides were removed from `providers.json` (backup
  `providers.json.bak-20261129-desks-back-anthropic`), so set-core, set-agent-comm and
  set-claude-handoff desks resolve to the machine default. Verified:
  `/api/fleet/providers?project=<each>` → `anthropic` / `opus`, provenance `machine-default`.
  A desk already running keeps the provider it started with until its next start.
- **GLM keeps:** bulk mechanical steps, research digests, and review-shaped reading where a
  Sonnet or Opus session judges the result. No verdict runs on GLM (the `set-verdict` rule).
- **The 12-05 check is therefore closed** for coding. Re-open it only if GLM is to code again,
  and with a per-commit review like the one above, not a share or a green test.
