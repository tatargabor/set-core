# Token usage, 24 h to 2026-12-06 ~15:00 local — re-measure and reset-threshold replay

Asked by the owner on 2026-12-06, after the machine default moved from Opus to Fable: the last
day was still wasteful; the suspicion was that supervising sessions re-warm their cache while
the work they started runs; simulate what other token limits would have done; propose changes
that do not cost quality. Supervising sessions stay on the top model (owner, same request).

This is step 9 of [`token-usage-2026-11-28.md`](token-usage-2026-11-28.md), eight days later,
with the same method. Every figure is a measurement taken 2026-12-06 14:00–15:00 UTC+1.

## How it was measured

- `scripts/usage_scan.py 50 rows.jsonl` — every transcript modified in the last 50 h (739
  files, 34 745 unique `requestId`s), one row per request with what came in before it and the
  tools it called. The 24 h window holds 14 353 requests.
- Weights are API price ratios, as before: cache read 0.1, cache write 1.25 (5 min) / 2 (1 h),
  output 5, input 1. ⚠ Still an assumption about how the subscription quota counts, and it
  compares nothing across models.
- `scripts/usage_wake_kinds.py 24 rows.jsonl` — session classes and what starts a turn.
- `scripts/reset_policy_replay.py 24 rows.jsonl <reset cost>` — the replay below.
- `scripts/start_context_trend.py 16 2026-12-04` — first-call context of each session, by day.

## What the day cost

**433 M weighted**, 14 353 requests. Cache read **66 %**, cache write 23 %, output 11 %.
Opus 5.5 83 %, Sonnet 16 %, Fable 1 % (the switch happened at the end of the window).
Main interactive sessions 84 %, subagents 13 %, headless 3 %. Two trees take 74 %.

## The suspicion, measured: it is not re-warming, it is re-reading

- **A cold cache is rare.** 38 turns in the day started after more than an hour of idle and
  rewrote their context; no turn after a shorter gap did. The cold writes are 13.9 M, ~3 % of
  the day (44 calls). The 48-minute warm-idle clear already covers this case.
- **What costs is that every call re-reads the whole context at the cache-read price.** A main
  session makes a call every ~6 s while it works (median), and 11 854 calls a day at a median
  context of 160–230 k is **254 M weighted of re-reading** — whether the session supervises or
  implements.
- **Session classes** (172 main sessions): 54 owner-driven threads **55 %** of the main cost
  (start 110 k, running median 229 k), 76 fleet-started workers 32 % (start 102 k, median
  163 k, median peak 185 k), 42 desks 12.5 % (start 93 k, median 130 k).
- **What starts a turn** (1 847 turns): the owner typing or a mandate 39 %, a bus wake (the
  inbox watch exiting) **22 %** (262 turns, median 4 calls, 301 k per turn), another background
  command finishing 15 %, a subagent's result 8 %, a **meeting-transcript Monitor event 6 %**
  (663 turns of one call each at a 255 k context, 34 k per event), a queued message 6 %, a Stop
  hook 3 %. Almost every bus wake leads to real work: 9 of 262 turns touched only the bus.
- **91 % of the calls that use a tool carry exactly one tool call.** 50 % of all main calls sit
  in runs of three or more read-only calls (987 runs, median 4 calls, median context 194 k) —
  48 % of the main cost. Above 200 k, half the cost is single read-only Bash calls.
- **Pilot B (2026-11-28) is not being followed:** 1 `check-runner` spawn in 50 h, 3
  `set-glm-read` calls in 24 h (shipped the same day). An instruction at session start does not
  move a session that is 200 k deep.

## The start context grew back

First-call context of a desk session, median per day: **80 k** on 2026-11-23..27 → **93 k** on
2026-12-05/06. Fleet workers 91 k → 105 k. Owner threads after a clear ~98 k → 106–110 k.
Trees of the product family start at 102–105 k, set-core at 84 k.

Decomposed in set-core with a headless one-word run on Sonnet: default **72.6 k**; without MCP
servers 60.8 k (**MCP = 11.8 k**, was 8.1 k on 2026-11-28); without the skill list 67.2 k
(skills = 5.4 k); without both 55.4 k. What the MCP servers were used for in the same 24 h,
all sessions: **129 calls** — the browser extension 96, everything else under 10 each.

Each 10 k of start context is re-read by every call and rewritten by every start: about
**18.5 M weighted a day, ~4 %**. The regrowth alone is ~5 % of the day; MCP is ~5 %.

## Replay of reset thresholds

For each session, replay its calls with a reset (clear + handoff reload) before the next turn
once a rule fires; the context then restarts at the session's own start size + 22 k of
re-orientation and grows by the same increments. A reset is priced at a fixed cost: **550 k**
weighted central (handoff ~230 k as the auto-clear's own payback log measures, 150 k to write
the fresh start, ~170 k of re-orientation calls), 350 k optimistic, 900 k pessimistic. The
replay cannot see lost precision or redone work. Saved share of the main-session cost:

| rule | 350 k | **550 k** | 900 k | extra resets a day |
|---|---:|---:|---:|---:|
| reset at 200 k | 7.3 % | 1.5 % | −8.7 % | +106 |
| reset at 250 k | 7.4 % | 4.3 % | −1.1 % | +56 |
| reset at 300 k | 5.9 % | 4.2 % | 1.4 % | +30 |
| reset at 350 k | 2.9 % | 1.7 % | −0.5 % | +22 |
| after ≥5 min idle, context ≥200 k | 5.3 % | 2.5 % | −2.2 % | +50 |
| after ≥15 min idle, context ≥200 k | 1.9 % | 0.4 % | −2.3 % | +28 |
| after ≥30 min idle, context ≥250 k | 1.3 % | 0.5 % | −0.8 % | +14 |
| before a bus wake, context ≥250 k | 4.0 % | 2.3 % | −0.5 % | +30 |
| owner threads + desks at 300 k, workers untouched | 5.6 % | 4.3 % | 1.9 % | +25 |
| owner threads + desks at 250 k, workers untouched | 6.6 % | 4.3 % | 0.4 % | +41 |

- **Workers gain nothing from any lower limit** (−0.1 % at 250 k and 300 k): their median peak
  is 185 k, they finish before a limit matters. The 400 k trigger stays for them.
- **Owner threads and desks at 300 k** is the only rule that is positive at all three prices.
  250 k saves the same at the central price with 16 more resets and turns negative sooner.
  200 k loses. Resetting on idle does not pay below 250 k.
- The whole family of rules is worth **about 4 % of the day**, a fifth of what the 2026-11-28
  replay showed for controllers. The reason is the reset price, and two thirds of that price
  is the start context: writing ~100 k fresh and re-reading it on every re-orientation call.

## What follows, by measured size

1. **Start context** — ~4 % per 10 k, no effect on quality. Fleet-started sessions (118 of 172)
   start with only the MCP servers their project names; connectors no tree uses are denied per
   tree; the doctor's start-load line measures the real first-call context from transcripts
   (the regrowth came through plugins and connectors, which its instruction-size check does
   not see).
2. **Fewer calls at a large context** — 48 % of the main cost sits in read-only runs. Batch
   independent checks into one message or one command; re-measure the single-tool share on
   Fable before adding a rule. A reminder at the moment (a hook after a read-only run above
   200 k) rather than a rule at session start, since the start-up rule was not followed.
3. **Meeting-transcript events** — 6 % of the main cost. Batched per 60 s the 666 events become
   129 wakes; in a dedicated session held near its start size the same events cost half.
4. **Reset limit by class** — owner threads and desks at 300 k, warm-idle floor 250 k, workers
   as they are: ~4 %, and the least certain figure here.

Nothing here moves a supervising session to a smaller model.

## What changed the same afternoon (2026-12-06, 15:20–16:10)

The usage page then showed 39 % of the week used 21 hours after the reset and the Fable bar at
9 % after 35 minutes of Fable sessions (18 M weighted). The 327 M Opus and Sonnet tokens of those
21 hours moved the weekly bar by at most 39 %, so Fable draws several times more per token.

- **Default model:** sonnet at medium effort, in the CLI settings (owner) and in the fleet's
  provider default. The workers started after that still came up on Fable with `model from
  request` in the owner's log: a running controller session named the model in its own start
  calls. A default does not reach a session that carries the old instruction in its context.
- **Routing rule** (`73589dae`): GLM-5.3 codes bounded work again under a sonnet review of every
  diff; fable only by explicit choice.
- **Lean start** (`fd32bea3`): fleet starts drop configured plugins and MCP servers, −13.5 k
  measured in this tree; `set-doctor` gains `start-context`. Active after the agent owner restarts.
- **Heavy runs** (`86f20df9`, B-331/B-332): `--local` needs a reason under prefer remote, a full
  host is waited for (10 min at most), the ledger records why a run stayed. B-334: one project's
  host runs fail 45 % of the time, 11 with exit 127 — the likely reason sessions passed `--local`.
- **Rule refresh hook:** a changed always-loaded instruction file reaches running sessions as
  context, once. Proven in one live process: with the hook the answer followed the edited rule,
  without it the session kept the old text. A resumed session re-reads its instructions by itself.
- **Procedure review of the two busiest trees** (a Sonnet subagent over the same rows): 70 fleet
  workers in one tree cost 69 % of it, 26 of them never edited a file, and the median worker has
  spent 72 % of its cost before its first edit; a plan-review chain on Opus is 14 % of the other.
  The items went to the desks that own them.

## Re-measured after the restart (2026-12-06, 16:10–16:23)

Same scan (`scripts/usage_scan.py 2 rows.jsonl`), rows of the day bucketed per 5 minutes and model.
⚠ A 13-minute window (the scan ran at 16:23, so the 16:20 row is three minutes): it shows that the burn stopped, not what an hour costs now. The hourly
figure is owed after a working day on the new default.

| 5 min from | Fable | Sonnet | total |
|---|---|---|---|
| 15:50 | 6.9 M, 13 sessions | 5.4 M | 12.5 M |
| 16:05 | 4.3 M, 12 sessions | 8.4 M (the restart's cache writes) | 12.8 M |
| 16:10 | 0.7 M, 1 session | 5.2 M | 6.0 M |
| 16:20 | 0.35 M, 1 session | 3.9 M | 4.2 M |

- **Fable:** one session is left on it, this thread's own. **Opus:** no request since 15:15.
  Every fleet-started process carries `--model claude-sonnet-5-5` or no model, and the lean
  `--settings` (`ps`, 16:18). The 11 `model from request` lines after the restart are the restore
  itself, all `sonnet` (`journalctl --user -u set-agent-owner --since 16:08`).
- **Opus was still pinned where nobody had looked:** 25 agent definitions in 13 other trees carry
  `model: opus`, 12 with `effort: high` (`grep -rlE '^model: *(opus|claude-opus)'` over each
  registered tree's `.claude/agents`). A definition's model outranks the machine default. The
  owner's rule — no Opus — is now in the routing rule; the trees' desks were asked to move them
  to `sonnet`, and the migration seed's Anthropic default went from `opus` to `sonnet`.
- **Lean start, at real fleet starts — far less than the headless figure.** First-call context
  against earlier starts of the same tree and class (2026-12-05 to the restart): two workers of
  one tree **100.7 k** against a median of 102.2 k (n=113; 102.1 k for the 53 started before any
  lean setting) — **−1.4 k**; one desk of another tree **86.5 k** against 95.2 k (n=13) — −8.7 k.
  The −13.5 k above was a headless one-word run in set-core. ⚠ A proxy: a fleet start is an
  interactive session, where MCP tools are already deferred to their names, so dropping a server
  frees less. n=3; repeat over a day's starts before quoting either number.
- **What a worker's start in the busiest tree is made of:** 27.7 k shared prefix (cache read,
  identical in all three starts) + 73 k written for the tree. That tree's always-loaded rules are
  100 KB, one file 36.5 KB (`wc -c`, rules without `paths:`). The family's umbrella desk holds
  that item already; it is about three times what the lean start can save there.

## Correction: the scan did not see GLM (B-340)

`scripts/usage_scan.py` keyed a request on `requestId`; a GLM record carries `message.id` only, so
every table above counts **zero** GLM requests. Found by the session building the usage chart. With
the key fixed, the 24 hours ending 2026-12-06 17:40: 18 251 requests, 570 M weighted — Opus 59.8 %,
Sonnet 23.3 %, Fable 16.0 % (91 M), Haiku 0.5 %, **GLM 0.4 %** (144 requests, 2.3 M). ⚠ The weights
are Anthropic price ratios; a GLM token is not priced or limited the same way, so its share is a
volume, not a cost. The Opus-era figures above are otherwise unaffected: every Claude record carries
a `requestId`.

A second host was checked the same day: the run host's own account made 3 requests in 7 days
(0.3 M); its default model was `opus` and is now `sonnet`. Another account runs an agent there; it was
not read.

## Measurements still owed

- The hourly weighted spend over a working day on the sonnet default (the window above is 13 minutes).
- The lean start over a day's fleet starts, per tree and class (n=3 so far).
- The read-run ledger after a week: the share of single read-only runs before and after the notice
  (`read-run-nudge` task 3.2).
- Rule refresh after a Claude Code upgrade: `--resume` re-reads instruction files by itself, so
  only one running process proves delivery — edit a rule between two messages of one headless
  session, hook on and hook off, and record the version (moved here from `rule-refresh-hook` task 3.2).
