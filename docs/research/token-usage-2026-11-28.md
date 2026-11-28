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

## Auto-clear — the real defect is that compaction comes first

- **59 clears** in the week (41 on size, 18 on warm idle). Each logs its own payback: a
  typical one costs ~150 k input-equivalents to write the handoff and saves ~680 k within
  20 requests — **net ~+530 k each**. The mechanism is sound.
- **Auto-compaction ran 116 times; on Opus 63 of 94 at 350–400 k** (`preTokens` ≈ 367 k).
  Opus 5.5 reports `contextWindow: 1000000` (measured with `claude -p … --output-format json`),
  and `~/.claude/settings.json` sets `autoCompactWindow: 550000` for `claude-opus-5-5` — the
  compaction point is ≈ ⅔ of that. The watchers' size thresholds are 400 k / 550 k. So an
  implementation session is compacted at ~367 k and **never reaches the size trigger**; the
  clear only gets a chance at the warm-idle stop (B-256).
- The ⅔ ratio is inferred from one setting and one cluster of values. It is the first thing
  to verify: change the window, read the next `preTokens`.
- **At a stop** the warm-idle trigger works as designed — 48 min idle, before the 1 h cache
  TTL lapses, floor 300 k in set-core's unit (owner decision 2026-11-24). A resume after more
  than an hour cold-writes the context: 148 such resumes this week, 28 M cache write — about
  3 % weighted. That is what the warm-idle clear exists to prevent.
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

## The plan, in order

1. **Make the gauge true (B-255).** `set-usage` dedupes by `requestId`, and gains a weighted
   view, so every later step is measured on the right number. *set-core, direct fix.*
2. **Let compaction come AFTER the clear, not before (B-256).** Keep the room implementation
   needs — the owner's figure is 400–500 k:
   - raise `autoCompactWindow` for `claude-opus-5-5` so the compaction lands near 500–550 k
     (≈ 750–800 k if the ⅔ ratio holds — verify on the next `preTokens`);
   - the size trigger for the Opus/Fable seats goes to **450 k**, below that point;
   - the warm-idle stop keeps its **300 k** floor.
   Compaction stays as the last resort only. Expected gain is mostly quality (a handoff
   instead of a lossy summary) plus each clear's measured net ~+530 k; the token saving is
   modest and must be measured, not promised. *Settings are machine-wide — the owner's call;
   the threshold lives in the handoff package — agree with its desk.*
3. **Cut the baseline by ~30 k per session.** Simulated on the week's rows: −9..−16 % of
   main-session input, plus the same share of every subagent's and headless run's cache write.
   - Global `~/.claude/CLAUDE.md`: the email procedure and the superseded-rule history move
     into a skill — they load in ~3000 sessions a week and are used in a handful.
   - set-core `CLAUDE.md` (36 KB): the historic "why" paragraphs move to the docs they cite;
     the file keeps the rule lines. `sentinel-autonomy.md` belongs to the retired engine.
   - `MEMORY.md` 10 KB: prune the entries about the retired engine's E2E runs.
   - The same pass in the two largest consumer trees, by their own desks.
   - Check what the claude.ai connectors add to every session and turn off the unused ones.
4. **Headless runs get a lean start.** No project `CLAUDE.md`, no skill list, no MCP
   (`--strict-mcp-config`, an explicit `--system-prompt`, `--setting-sources` as narrow as the
   run allows). The 188 k digest run first. Expected: most of the 13 % weighted, whose two
   thirds is baseline cache write.
5. **Effort per purpose, not one global `high`.**
   - hook classifiers and other one-decision runs: `low`;
   - headless digests, briefs, subagent searches, auto-answer pre-checks: `medium`;
   - interactive implementation and planning: `high` stays.
   Measure output per request and the turn count before/after on the interactive seats before
   lowering anything there.
6. **Route bounded work to GLM, with a fallback.**
   - read-only search subagents (`Explore` and kin) default to Sonnet or GLM — subagents are
     13 % weighted, half of it Opus;
   - a GLM pre-pass decides whether an auto-answer question needs an Opus fork at all;
   - every GLM call site falls back to Anthropic on a 429 and logs it.
7. **Make provider failure visible (B-257)** — a watchdog probe on `429 [1113]/[1302]`.
8. **Refuse obvious outward-step questions before the auto-answer fork.**
9. **Re-measure in one week** with the same method, weighted, and append the result here.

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
- **Same day, found while revising:** the first version ranked by raw tokens. Weighted by
  price, cache write is 29 % of the week and headless runs are 13 %, not 4 %. Steps 4–5 follow
  from that.
