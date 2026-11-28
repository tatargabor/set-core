# Token usage, week of 2026-11-21 .. 2026-11-28 — measurement and optimisation plan

Asked by the owner on 2026-11-28: review the last days' token use, how the auto-answer and
the auto-clear performed, how much GLM is used, and plan how to spend less without running
out.

Every figure below is a measurement with a timestamp (2026-11-28, ~17:40 local). The scan
script and its raw rows lived in the session scratchpad; the method is stated so it can be
re-run, not trusted.

## How it was measured

- **Transcripts:** every `~/.claude/projects/**/*.jsonl` modified in the last 7 days
  (3589 files, subagent transcripts included). One row per **unique `requestId`** — the
  runtime writes one line per content block, all carrying the same `usage`, so summing lines
  over-counts (see B-255).
- **Auto-answer:** `~/.local/share/set-core/auto-answer/decisions.jsonl`, last 7 days. Its
  forks run with `--no-session-persistence`, so they are **absent from the transcripts**;
  this file is the only place their cost exists.
- **Auto-clear:** every `.set/handoff/auto-clear.log*` under the registered trees (41 files).
- **Compactions:** `compact_boundary` records in the same transcripts.

## What the week cost

| | value |
|---|---|
| unique requests | 54 026 |
| cache read | **10.0 B** tokens (`set-usage --week` says 19.6 B — double-counted, B-255) |
| cache write | 249 M (+ 73 M from auto-answer forks, not in transcripts) |
| output | 41 M |

**By model** (share of all tokens): Opus 5.5 **81 %**, Sonnet 5.5 5.4 %, GLM-5.3-flash
**5.4 %**, Fable 5.2 4.1 %, Sonnet 4.6 3.0 %, Haiku ≤ 1 %.

**By caller:** interactive main sessions 85.5 %, their subagents 10.1 %, headless `-p` runs
4.4 %. Automation is not where the tokens go — every headless hook/decider/brief together is
under 5 %.

**By project:** the top four trees take 60 % (19 %, 16 %, 12 %, 12 %); set-core itself is
12 %.

## Where the tokens actually go — two levers explain most of it

Cache read is ~98 % of all input, and a request's cache read is simply **its context size**.
So the cost is *requests × context*, and two parts of the context dominate:

1. **The fixed baseline** — system prompt, tool schemas, `CLAUDE.md` + rules + memory index,
   skill list, MCP instructions and deferred-tool lists. Median first-request context of an
   interactive session in a large tree is **72–106 k** tokens (set-core 84 k). **43 % of all
   main-session cache reads is this baseline being re-read**, every request. The always-loaded
   instruction text alone is 114 KB in set-core (36 KB `CLAUDE.md`, 15 KB global
   `~/.claude/CLAUDE.md`, 10 KB `MEMORY.md`, 12 KB `release-safety.md`, …) and 117 KB in the
   largest consumer tree.
2. **Long sessions.** 63 % of cache reads come from requests whose context is above 200 k.

Counterfactual on the measured rows (each main session replayed with a clear at threshold T,
restarting at its own baseline + 15 k handoff):

| change | main-session input | saving |
|---|---|---|
| clear at 400 k (≈ today) | 8.75 B | −5 % |
| clear at 300 k | 7.61 B | −17 % |
| **clear at 250 k** | 7.07 B | **−23 %** |
| clear at 200 k | 6.43 B | −30 % |
| baseline −20 k | 8.36 B | −9 % |
| baseline −35 k | 7.73 B | −16 % |
| **clear at 250 k + baseline −30 k** | 6.11 B | **−34 %** |

## Auto-clear — works when it fires, but it fires too late to win

- **59 clears** in the week (41 on size, 18 on warm idle). Each one logs its own payback:
  a typical one costs ~150 k input-equivalents to write the handoff and saves ~680 k within
  20 requests — **net ~+530 k each**. The mechanism is sound.
- **But auto-compaction ran 116 times**, 64 of them at 350–400 k — *below* the 400 k / 550 k
  size thresholds the watchers log. The runtime compacts first, the context drops, and the
  clear's size trigger never becomes true. A compaction is the expensive, lossy version of
  the same act (B-256).
- Smaller blockers, each seen in the log: a clear skipped because presence is `unknown`
  (238 passes), a nudge with no writer path (168), sessions excluded by `--started-after`
  (166 passes — B-211).

## Auto-answer — useful, mostly cheap, a few avoidable forks

- **786 decisions** in 7 days, 781 by fork. 116 written, 174 closed quietly, 341
  no-decision, 88 excluded, 20 below the bar.
- Cost: **136 M cache read + 73 M cache write** — ~2 % of the week, but the 73 M cache write
  is +29 % on top of the week's transcript-visible cache writes, and it is the expensive
  kind (1 h TTL). 98 % of forks run on Opus because a fork follows the session's model (D8).
- Where a human answered too and the auto-answer had a choice: **37 of 47 agreed (79 %)**.
- ~35 forks per week ended `excluded` for an outward step the text already named (send,
  publish, delete, production, pay) — those could be refused before the fork is paid for.

## GLM — under-used, and it was down for three days without anyone noticing

- 3 700 requests, 5.4 % of tokens. 80 % of it is one tree's interactive GLM session; the
  rest is headless lanes.
- **2026-11-24 .. 11-27 GLM returned `429 [1113] Insufficient balance or no resource
  package`**, then `[1302] Rate limit reached` on the 27th. Daily GLM requests dropped from
  ~850–1080 to 12, 0, 1. Nothing reported it — no watchdog probe reads provider errors (B-257).
- Measured latency: `set-glm --check` time-to-first-token 10.5 s on a one-line prompt; the
  auto-answer's Opus forks median 9.1 s end to end. GLM is slower, as the owner said.

## The plan, in order

Each step names what it is expected to save, so it can be measured after.

1. **Make the gauge true (B-255).** `set-usage` dedupes by `requestId`. Without this every
   later saving is measured against a number twice too big. *Direct fix, set-core.*
2. **Move the auto-clear below the compaction point (B-256).** Size threshold **250 k** for
   the Opus/Fable seats (today 400 k / 550 k), warm-idle floor down to 200 k. Expected **−15..−23 %** of main-session
   input. *Lives in the handoff package; ask its desk over the bus, then roll to the trees.*
   Measure after: FIRE count up, `compact_boundary` count down, the payback lines stay net
   positive.
3. **Cut the baseline by ~30 k per session.** Expected **−9..−16 %**, and it compounds with 2.
   - Global `~/.claude/CLAUDE.md`: the email procedure and the superseded-rule history move
     into a skill — they load in all ~3000 sessions a week and are used
     in a handful.
   - set-core `CLAUDE.md` (36 KB): the historic "why" paragraphs move to the docs they cite;
     the file keeps the rule lines. `sentinel-autonomy.md` belongs to the retired engine.
   - `MEMORY.md` 10 KB: prune the run-specific entries (E2E run findings of a retired engine).
   - The same pass in the two largest consumer trees, by their own desks.
   - Check what the claude.ai connectors add to every session (deferred-tool lists and MCP
     instructions) and turn off the ones a project never uses.
4. **Route bounded work to GLM, with a fallback, not instead of Opus.**
   - Subagents: `Explore` and other read-only search subagents default to GLM or Sonnet
     (10 % of tokens today, 52 % of it Opus).
   - The auto-answer's `excluded` pre-check and its `closed` (finished-turn) cases do not need
     the session's model — a GLM pre-pass decides whether an Opus fork is needed at all.
   - Headless lanes, briefs, triage: already cheap models; keep.
   - **Never** without a fallback: every GLM call site falls back to Anthropic on a 429, and
     logs it.
5. **Make GLM failure visible (B-257).** A watchdog probe counts `429 [1113]` / `[1302]`
   synthetic errors in recent transcripts and raises one finding with the provider name.
6. **Refuse obvious outward-step questions before the fork** in the auto-answer (~35 forks a
   week). Small, but it is pure waste.
7. **Re-measure in one week** with the same method and append the result here.

What this plan deliberately does not do: lower the model of interactive sessions. Opus is
81 % because the work is done there; the cheaper act is to make each Opus request smaller.
