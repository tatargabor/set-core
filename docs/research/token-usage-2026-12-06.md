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

## Waking a large idle session — what a warm compact would save (2026-12-07)

Question: a session at 200 k or more goes idle while it waits (background shell, background
agent, another session's message) and is woken later. If its cache has expired, the wake rewrites
the whole context. Would a `/compact` while the cache is still warm pay? Measured over the main-chain
requests of every transcript modified in the last 7 days (1 674 sessions, 71 356 requests), with
the weights of this note (input 1, output 5, cache read 0.1, cache write 1.25 / 2).

How to read the numbers:

- A wake is a request with context >= 200 000 tokens after a gap >= G minutes in the same session.
- `cw_share` is cache creation divided by context of the first request after the gap.
- The cost "at 40 k" keeps the measured cold share, because a compacted cache expires after the
  same gap. It is the upper bound of the saving on the wake itself.
- Trigger classes come from the record metadata between the two requests: person (typed, queued,
  slash command), bg-notif (task notification), peer (message from another session), hook,
  toolres (a foreground tool simply ran long, so nothing was idle), unknown.
- "Following turns" are the requests after the wake until the next gap >= G or the end. At 40 k
  they are priced with context = 40 000 + tokens added since the wake; only cache-read tokens shrink.
- Compact cost = the pre-gap context at cache-read weight + 4 000 output tokens, one per
  non-person wake (bg-notif, peer, hook, unknown). The variant adds a 40 k cache write of the result.

Raw output of the script (7 days):

```
wakes (gap>=5 min, ctx>=200000) = 788

TABLE 1  wakes by gap bucket: cold share and trigger class
bucket      wakes  ctx_sum  cw_sum   cr_sum   cw_share  wakes_cw>50%    person  bg-notif      peer      hook   toolres   unknown
5-20          571  168.84M   1.53M  167.29M        1%           1%        89       355        30         0        97         0
20-45         110   32.17M   0.48M   31.69M        1%           1%        27        63         9         0        11         0
45-60          43   14.52M   0.23M   14.29M        2%           0%        37         2         0         0         4         0
60-120         27    7.20M   5.45M    1.76M       76%          89%        15         5         4         0         3         0
120+           37   10.18M   9.29M    0.89M       91%         100%        22         9         1         0         5         0

TABLE 2  trigger class x gap bucket: wakes and cold share (cw / ctx)
person    5-20: 89 (3%) | 20-45: 27 (5%) | 45-60: 37 (2%) | 60-120: 15 (80%) | 120+: 22 (91%)
bg-notif  5-20: 355 (0%) | 20-45: 63 (0%) | 45-60: 2 (0%) | 60-120: 5 (59%) | 120+: 9 (93%)
peer      5-20: 30 (2%) | 20-45: 9 (1%) | 45-60: 0 (-) | 60-120: 4 (70%) | 120+: 1 (88%)
hook      5-20: 0 (-) | 20-45: 0 (-) | 45-60: 0 (-) | 60-120: 0 (-) | 120+: 0 (-)
toolres   5-20: 97 (1%) | 20-45: 11 (0%) | 45-60: 4 (1%) | 60-120: 3 (90%) | 120+: 5 (91%)
unknown   5-20: 0 (-) | 20-45: 0 (-) | 45-60: 0 (-) | 60-120: 0 (-) | 120+: 0 (-)

TABLE 3  per minimum gap G: first request after the gap
G     wakes sessions  cw_sum   cr_sum  cw_share  cost_real  cost_at_40k  upper_bound_saving
5       788      203  16.97M  215.92M        7%     57.85M       10.22M       47.63M
20      217      113  15.44M   48.63M       24%     36.35M        5.82M       30.53M
45      107       75  14.96M   16.94M       47%     31.97M        5.02M       26.95M
60       64       50  14.74M    2.65M       85%     29.97M        4.68M       25.30M
120      37       29   9.29M    0.89M       91%     18.79M        2.83M       15.96M

TABLE 4  per G: wakes by trigger class (all) and open own background task at gap start
G       person  bg-notif      peer      hook   toolres   unknown   | open_bg  open_monitor_only  none   (non-person, non-toolres wakes)  sessions_with_wake  sessions_nonperson
5          190       434        44         0       120         0   |     402                11     65                                          203    154
20         101        79        14         0        23         0   |      80                 4      9                                          113     61
45          74        16         5         0        12         0   |      19                 0      2                                           75     19
60          37        14         5         0         8         0   |      17                 0      2                                           50     17
120         22         9         1         0         5         0   |       9                 0      1                                           29     10

TABLE 5  non-person wakes (bg-notif, peer, hook, unknown; toolres excluded): turns after the wake and compact net
G   wakes  fol_req_total  fol_median  fol_cost_real  fol_cost_hyp  wake_saving  fol_saving  compact_cost  NET   NET_with_40k_write
5      478          7204        9.0        274.56M        96.89M      20.14M    177.67M       23.57M  174.24M      150.34M
20      93          2601         16         99.48M        37.42M       9.33M     62.05M        4.56M   66.82M       62.17M
45      21           868         23         32.61M        13.89M       7.35M     18.72M        1.01M   25.06M       24.01M
60      19           840         23         31.82M        13.96M       7.30M     17.86M        0.91M   24.25M       23.30M
120     10           348       22.0         14.07M         5.40M       4.61M      8.67M        0.49M   12.80M       12.30M

TABLE 6  same, by trigger class for G=20 and G=45 (net of one compact per wake)
G=20  person    wakes= 101  saved=  71.45M  compact_cost=   4.88M  net=  66.57M
G=20  bg-notif  wakes=  79  saved=  59.86M  compact_cost=   3.90M  net=  55.96M
G=20  peer      wakes=  14  saved=  11.53M  compact_cost=   0.66M  net=  10.87M
G=20  hook      wakes=   0  saved=   0.00M  compact_cost=   0.00M  net=   0.00M
G=20  unknown   wakes=   0  saved=   0.00M  compact_cost=   0.00M  net=   0.00M
G=20  toolres   wakes=  23  saved=  30.08M  compact_cost=   1.17M  net=  28.91M
G=45  person    wakes=  74  saved=  56.31M  compact_cost=   3.64M  net=  52.67M
G=45  bg-notif  wakes=  16  saved=  19.39M  compact_cost=   0.79M  net=  18.59M
G=45  peer      wakes=   5  saved=   6.68M  compact_cost=   0.22M  net=   6.47M
G=45  hook      wakes=   0  saved=   0.00M  compact_cost=   0.00M  net=   0.00M
G=45  unknown   wakes=   0  saved=   0.00M  compact_cost=   0.00M  net=   0.00M
G=45  toolres   wakes=  12  saved=  15.52M  compact_cost=   0.61M  net=  14.91M

```

(Table 4's last two columns: distinct sessions with any wake, and with a non-person wake. In its
open-task columns the wake counts are for non-person, non-toolres wakes.)

What the data shows, as counts:

- **The cache lifetime on this account is one hour.** Wakes after 5-60 minutes are 1-2 % cache
  creation (724 wakes, 0-1 % of them cold); wakes after 60-120 minutes are 76 % (89 % of them cold);
  after 120+ minutes 91 % (all cold). The 1-hour write class is what these sessions use.
- At G=60 there are 64 wakes in 50 sessions, and they hold 14.7 M of the 17.0 M cache-creation tokens
  of all 788 wakes.
- Non-person wakes below 45 minutes are warm: the wake itself saves almost nothing there beyond
  reading less per turn. The 5-20 bucket is dominated by bg-notif (355 of 571).
- Triggers at gap >= 20: person 101, bg-notif 79, peer 14, toolres 23, hook 0, unknown 0.
  At gap >= 45: person 74, bg-notif 16, peer 5, toolres 12.
- Own background task open at the start of the gap (non-person wakes): G=20 80 of 93 (4 more had
  only a Monitor, 9 none); G=45 19 of 21; G=60 17 of 19; G=120 9 of 10. So nearly all wait on
  work the session itself started.

Instrument check: wake 121 of one session (bg-notif, gap 82.7 min, context 359 447, cache
creation 331 753) was re-derived with separate code from that file's raw records: previous request
at 16:45, a task-notification record (origin kind task-notification) at 18:08:08, the request at
18:08:21, with the same context and cache-creation numbers.

Not measured, and worth knowing before reading the net:

- Whether a compact loses work quality or details the session still needs.
- Sessions that were cleared instead of left idle; real compactions in the data are not modelled.
- Whether the compact can be started at the beginning of a gap at all: the policy needs to know
  in advance that the next wake is not a person prompt. The net above counts a compact only for
  wakes that turned out non-person; compacting every gap would also pay for person wakes
  (Table 6 shows the saving there is of the same size, which says the "following turns" part is
  a general effect of a smaller context, not of the idle wait).
- "Following turns" saved is the bulk of every net (62 of 67 M at G=20) and is not specific to
  idleness: it is what any compaction to 40 k would save over those turns. The part that belongs
  to the idle wake is the wake itself, 9.3 M at G=20 and 7.4 M at G=45.
- Later wakes of the same session are priced at their real size even when an earlier compact
  would have shrunk them, so at small G the totals are not additive across wakes.
- The toolres class (a foreground tool that ran long) cannot be compacted during the wait.
- Open-task detection counts `run_in_background` launches and Monitor launches with no completion
  notification; tasks stopped by hand are counted as still open.

Reproduce (about 10 seconds, 7 days):

```
.venv/bin/python docs/research/scripts/idle_wake_scan.py 7
```

## Counterfactual replay — context cap and compact-at-wait policies (2026-12-07)

The owner rejected a guessed context cap ("80k is very little, especially if the controller also
fixes things") and asked for a calculation on real sessions. `docs/research/scripts/context_policy_replay.py`
replays the real request sequences of the last 7 days under policies. Same growth per request, same
gaps, same outputs; only the context policy changes.

**Data.** 62 144 main-chain requests in the 662 sessions that reached 150 000 tokens at least once
(1 675 files read; synthetic records with an all-zero usage are dropped). STEERING = at least 3 agent
launches (Agent/Task tool, or a `set-fleet-ask` / fleet-mandate command) or at least 3 messages from
other sessions: 195 sessions, 26 804 requests. OTHER: 467 sessions, 35 340 requests.

**Cache model.** Lifetime 60 minutes (measured in the section above: cache-creation share of a wake
is 1-2 % up to 60 minutes, 76 % at 60-120). A request after a shorter gap pays the previous context at
cache-read weight and its new tokens at the write weight; after a longer gap, as the first request,
and after a real drop it pays the whole context at the write weight. The write weight is the measured
mix of this data: **2.0**, so every write on these machines is the 1-hour class. Other weights as in
this note (input 1, output 5, cache read 0.1). A compact costs the context at cache-read weight, 4 000
output tokens, and the compacted context S written once at the write weight (the last part is more
than the 4 000-token rule of the first measurement, and makes a compact cost about twice as much).

**Validation of the model against the real usage fields (policy A):**

| kind | real | model | error |
|---|---:|---:|---:|
| STEERING | 885.1M | 891.0M | +0.7 % |
| OTHER | 1 056.6M | 1 086.5M | +2.8 % |

Both are under the 15 % limit.

**Real compactions in the data: 2** (`compact_boundary` records; context before 513 k and 516 k,
after 178 k and 184 k). A context drop below 70 % of the previous request is the detector, and
27 drops found before dropping zero-usage records were that artefact. Fewer than 10, so **S = 40 000**,
as asked. Most large sessions here are not compacted, they are reset by clear and handoff into a new
session, which this replay cannot see.

### Policy table, STEERING sessions (M = million weighted tokens)

B(T) compacts at a wait point (turn ends at context >= T and the next request is >= 5 min away; warm).
C(T) compacts at any turn end at context >= T, right before the next request (cold if that gap exceeds
the cache lifetime). Compactions per session-day over all session-days with a request.

```
policy        cost    saved  saved% compacts per-day mean  p90  ctx p50  ctx p90  >=200k
A           891.0M                         0         0.00    0   227460   362491     61%
B(80k)      612.4M   278.6M   31.3%      381         1.71    4   104606   237462     17%
B(120k)     630.0M   261.0M   29.3%      265         1.19    2   121277   239226     18%
B(160k)     664.2M   226.8M   25.5%      195         0.87    2   142407   249786     22%
B(200k)     700.8M   190.2M   21.3%      144         0.65    1   160099   261505     28%
B(250k)     737.4M   153.6M   17.2%      110         0.49    1   174001   278120     38%
B(300k)     787.0M   104.0M   11.7%       85         0.38    1   192942   302013     47%
B(400k)     876.1M    14.9M    1.7%       17         0.08    0   223835   355394     60%
C(80k)      516.8M   374.2M   42.0%     1154         5.17    8    60610    77512      0%
C(120k)     513.0M   378.0M   42.4%      573         2.57    4    80315   113580      0%
C(160k)     555.1M   335.9M   37.7%      364         1.63    3   104975   150383      0%
C(200k)     602.4M   288.6M   32.4%      250         1.12    2   127642   185544      1%
C(250k)     663.4M   227.6M   25.5%      147         0.66    1   151753   227063     22%
C(300k)     728.4M   162.6M   18.2%      116         0.52    1   172279   269329     37%
C(400k)     859.1M    31.9M    3.6%       55         0.25    1   217749   343630     57%
```

OTHER sessions (same columns, shortened): A 1 086.5M; B(80k) saves 14.8 %, B(120k) 14.1 %, B(160k) 12.1 %,
B(200k) 9.7 %, B(250k) 7.0 %, B(300k) 4.0 %, B(400k) 0.1 %; C(80k) 32.5 %, C(120k) 34.4 %, C(160k) 29.2 %,
C(200k) 24.2 %, C(250k) 17.6 %, C(300k) 12.1 %, C(400k) 1.1 %. Compactions per session-day, B(200k) 0.16
(p90 1), C(200k) 0.55 (p90 1). Median replayed context at C(200k) 132 k, at B(200k) 166 k.

### STEERING sessions: how big, how fast, how often a cap would compact

- Real context of every request: p10 131 366, p50 227 460, p90 362 491, max 559 158 tokens.
- Growth per active hour (162 sessions with at least 0.25 active hours; active = requests less than
  5 minutes apart): median 343 074, p90 516 231 tokens per hour.
- Active minutes between two consecutive compactions, pooled over sessions:

```
     T  C: compacts  intervals  median min  p10 min    B: compacts  intervals  median min
   80k         1154        959         6.1      2.1            381        229        13.9
  120k          573        378        13.4      6.9            265        115        22.6
  160k          364        176        23.1     13.6            195         52        34.0
  200k          250         79        32.4     20.4            144         18        39.9
  250k          147          8        46.6     31.2            110          2        71.6
  300k          116          1       108.4    108.4             85          1       138.0
  400k           55          0         0.0      0.0             17          0         0.0
```

At a hard cap of 80k a steering session compacts about every 6 active minutes (p10 2 minutes); at
120k every 13; at 160k every 23; at 200k every 32. The reason is the growth rate above: 343 k tokens an
hour fills 80 k in about 14 active minutes after a 40 k restart, and the median interval is shorter
because growth is bursty. Intervals are only counted between two compactions of one session, so the
large-T rows rest on few intervals.

### What the growth consisted of

Share of the tokens added by non-compaction steps. Characters are converted at one ratio calibrated on
the data: **0.488 tokens per character** (growth minus the previous output, divided by the characters of
every record added). The ratio is higher than ordinary text, because attachments and system reminders
are not counted in the characters, so tool-result shares are an upper estimate.

| source | STEERING | OTHER |
|---|---:|---:|
| own Bash results | 37 % | 43 % |
| own Read results | 4 % | 15 % |
| own Grep/Glob results | 0 % | 1 % |
| subagent results (Agent/Task tool results) | 1 % | 0 % |
| person prompts | 0 % | 0 % |
| messages from other sessions | 0 % | 0 % |
| the assistant's own output | 44 % | 33 % |
| other tool results | 2 % | 1 % |
| notifications and other text | 9 % | 4 % |
| unattributed | 4 % | 2 % |

Total growth 44.2 M (STEERING) and 65.6 M (OTHER). Results of background agents arrive as task
notifications, so they sit in "notifications and other text", not in "subagent results".

### Delegation (D), rough

Own Bash/Read/Grep/Glob results replaced by a 300-token report each; the removed tokens charged once at
the Sonnet input weight (1). Rough: it assumes the delegated work needs no more reading than the
original and that quality is unchanged.

| kind | A | 50 % delegated | 80 % delegated |
|---|---:|---:|---:|
| STEERING | 891.0M | 821.2M, saves 7.8 % | 779.3M, saves 12.5 % |
| OTHER | 1 086.5M | 984.7M, saves 9.4 % | 924.9M, saves 14.9 % |

### Model weights (E)

The note has weights per token type only, no per-model ones. Assumed multipliers in units of the Sonnet
input price: sonnet 1; opus 1.667 (list-price ratio); fable 4.2 (the ratio of weekly-bar movement per
weighted token measured on 2026-12-06: 9 % / 18 M against 39 % / 327 M); other models 1.

| kind | A at the note's weights (= all Sonnet) | as run (usage x multiplier) | all Fable | request mix |
|---|---:|---:|---:|---|
| STEERING | 891.0M | 1 896.6M | 3 742.2M | opus 19 237, fable 4 958, sonnet 2 609 |
| OTHER | 1 086.5M | 1 807.1M | 4 563.4M | opus 26 094, sonnet 5 574, fable 1 961, glm 1 711 |

### Combined (F): B(T) for the two best T, with D at 50 %

| kind | B(80k)+D50 | B(120k)+D50 |
|---|---|---|
| STEERING | 578.7M, saves 35.0 % | 598.3M, saves 32.9 % |
| OTHER | 848.2M, saves 21.9 % | 858.7M, saves 21.0 % |

### Lost-context check: re-reads after a compaction

Not reliable here, skipped as a result: only 2 real compactions exist, which gives 2 windows with
no Read call at all. The control rate is 7 % (195 of 2 963 Read calls in 4 652 windows of 15 requests
with no drop within 15 requests either side read a path already read earlier in the session).

### Instrument check

One STEERING session of 124 requests: real priced total 5.0 M, model baseline 5.1 M, B(200k) replay
3.6 M. B(200k) reports 2 compactions. By hand from the request list: real requests at or above 200 k
with a next gap of 5 minutes or more are at index 40 (240 710, 6.2 min), 92 (355 072, 6.4 min), 116
(403 413, 8.8 min) and 117. After the first compaction the replayed context at index 92 is 40 000 +
(355 072 - 240 710) = 154 362, below 200 k, so no compaction there; at 116 it is 40 000 + (403 413 -
240 710) = 202 703, equal to the replayed value, and the gap is 8.8 minutes, so the second compaction
fires; request 117 then starts at 40 k. Two, as reported.

### What is NOT measured

- Quality: whether a compaction loses information the session still needs, or what happens to work
  quality at a cap. The replay prices tokens only.
- Resets by clear and handoff (a new session) are not in the sequences; only 2 compactions are.
  S = 40 000 is the assumed size after a compaction, not a measurement.
- C(T) at low T is run on a growth that was produced by a session that was not compacting; a session
  that knows its context is small would behave differently (fewer broad reads).
- The delegation replay does not charge the subagent's own context and tool calls beyond one Sonnet
  read of the removed tokens, and assumes a report of 300 tokens is enough.
- Chars-to-tokens ratio and the subagent / own split are approximations (see above).
- Model multipliers are assumptions; the weights of the note do not compare models.
- Fleet-started workers and desks are not separated from owner threads, only steering from other.

Reproduce (about 10 seconds):

```
.venv/bin/python docs/research/scripts/context_policy_replay.py 7
.venv/bin/python docs/research/scripts/context_policy_replay.py 7 --check   # one session, B(200k) trace
```

## What the two measurements say (2026-12-07)

Written by the session that asked for them; a reading of the tables above, not a rule. No rule is
written from this yet: the owner chooses the threshold from the curve.

1. **A large session does not cool in 20 minutes on this account.** The cache lives one hour: a wake
   after 5 to 60 minutes rewrites 1–2 % of its context, a wake after 60 to 120 minutes 76 %. An idle
   session is cheap to wake for an hour and expensive after it.
2. **Compacting a waiting session is worth little for the wake itself.** For the wakes that were not
   the person's, the saving on the wake request is 9.3 M weighted tokens a week at a 20-minute gap and
   7.4 M at 45 minutes, against 891 M for the steering sessions' week: about 1 %. Most waits end
   inside the hour (79 background-notification wakes after 20 minutes, 16 after 45).
3. **The saving is in working at a smaller context, whenever the compact happens.** Compacting at a
   wait point saves 21 % of the steering sessions' cost at 200 k, 26 % at 160 k, 29 % at 120 k and
   31 % at 80 k. A hard cap saves more (32 % at 200 k, 42 % at 120 k) and costs more compactions.
4. **A low cap is not workable, as the owner said.** A steering session grows by a median of 343 k
   tokens per active hour and its real median context is 227 k. Under a hard cap it would compact
   every 6 active minutes at 80 k, every 13 at 120 k, every 23 at 160 k, every 32 at 200 k and every
   47 at 250 k. At a wait point only, the count stays under one compaction per session-day from
   160 k upward (0.87 at 160 k, 0.65 at 200 k).
5. **Delegating the controller's own shell output saves less than compaction** (8 % at half
   delegated, 12 % at four fifths). The largest source of growth is the assistant's own output
   (44 %), then its own Bash results (37 %).
6. **Three things these figures rest on, none measured here:**
   - the size after a compact is ASSUMED to be 40 000 tokens. The only two real compactions in the
     week went from about 515 k to about 180 k. If a compact of a 200 k session leaves 100 k and not
     40 k, every saving above is smaller. This is the first thing to measure, on real compacts;
   - what a compact costs in lost thread (work redone, files read again) could not be measured from
     two compactions;
   - sessions reset by a clear and a handoff start a new session, which the replay does not join.
7. **What this means for B-330** (a `/compact` instead of a `/clear` for a session with running
   background work): its reason is correctness — the session keeps the work it is waiting for —
   and not the cost of the wake, which is about 1 %.

## The size after a compact, measured (2026-12-07, late evening)

Point 6 above named the assumed 40 000 tokens after a compact as the first thing to measure. It is
measured now, and without compacting anybody's working sessions: the runtime records every
compaction in the session transcript, as a `compact_boundary` entry whose `compactMetadata` holds
`trigger`, `preTokens` and `postTokens`.

`python3 docs/research/scripts/compact_size_scan.py` over every transcript on the machine:

| size before | compactions | after: p10 | median | p90 | max |
|---|---|---|---|---|---|
| 150–200 k | 28 | 17 566 | 24 915 | 30 761 | 32 817 |
| 200–300 k | 163 | 20 553 | 28 976 | 43 778 | 50 934 |
| over 300 k | 527 | 24 507 | 45 609 | 65 877 | 109 624 |
| all | 720 | | 40 408 | 62 495 | |

720 compactions with both figures: 682 automatic, 38 by hand; 55 in October, 661 in November, 4 in
December. 355 of the 720 ended at or under 40 000.

One compaction was made for this measurement, with the owner's yes: a finished desk on Sonnet, typed
`/compact` through the fleet's owner. The runtime recorded 281 261 before, 17 292 after, 45 seconds.

What this says, and what it does not:

1. **For a session compacted at 200–300 k, the replay's 40 000 was pessimistic**: the median is
   about 29 000 and nine in ten end under 44 000. For a session left to grow past 300 k it was
   optimistic: the median is about 46 000 and one in ten ends above 66 000. So the saving of the
   wait-point policies at 160–250 k in the replay table stands or is slightly larger, and a larger
   session compacts to a larger remainder.
2. **The "515 k to about 180 k" figure in point 6 was a different quantity.** The same three
   compactions of 2026-12-04 record 62 750, 61 029 and 22 506 after. The 180 k was read from the
   next request, which also carries the system prompt, the tool list, the rule files and what the
   session read again. `postTokens` is the compacted conversation only.
3. **Not measured:** the size of the first request after a compact, per session; that is the figure
   the next wake pays for. It can be read from the same transcripts (the usage of the first
   assistant entry after each boundary) and is the next step before a rule. Also still not
   measured: what a compact costs in lost thread.
4. A side observation: after the compaction the fleet's agent list still showed 280 291 tokens for
   that session, marked `unmeasured` and `cold`; its figure is the last request's until the session
   takes a turn.

## The first request after a compact, and the replay with it (2026-12-08)

Point 3 of the section above left one figure open: what the session really works at right after a
compact. It is measured now, and it changes the replay's result.

`python3 docs/research/scripts/compact_size_scan.py --first-request` reads, after each
`compact_boundary`, the usage of the first main-thread answer (input + cache write + cache read):

| size before | measured | first request: p10 | median | p90 | max |
|---|---|---|---|---|---|
| 150–200 k | 20 | 100 143 | 104 054 | 138 945 | 147 896 |
| 200–300 k | 136 | 88 211 | 113 014 | 139 669 | 154 862 |
| over 300 k | 461 | 104 015 | 138 598 | 178 231 | 212 040 |
| all | 618 | | 131 197 | 173 676 | |

618 of the 720 compactions have an answer after the boundary; 102 have none (the session ended
there). The first request was at or under 40 000 in 0 of 618, under 60 000 in 1, under 80 000 in 3,
under 100 000 in 77. The first request minus `postTokens`: median 88 871, p10 69 803, p90 112 284.

So the size after a compact that matters is about 100–140 k, not the 40 k the replay assumed and not
the 25–45 k of `postTokens`. The difference is what every request carries whatever the conversation
holds (system prompt, tool list, rule files, memory index) plus what the runtime attaches again.

**A clear is not smaller.** `python3 docs/research/scripts/fresh_first_request_scan.py 7`, first
request of each session of the last 7 days: with a handoff reloaded at the start (an automatic
clear) n 175, p10 81 687, median 103 593, p90 113 579, one of them at or under 60 000; without one
(this group also holds headless runs) n 1 548, p10 29 129, median 73 282, p90 102 049.

**The replay with the measured size** (`REPLAY_S=<tokens> .venv/bin/python
docs/research/scripts/context_policy_replay.py 7`, steering sessions, 219 sessions, baseline 965.2 M;
the window is the 7 days before 2026-12-08, so the first column differs a little from the table of
2026-12-07):

| policy | S = 40 000 (the assumption) | S = 113 000 | S = 138 000 |
|---|---|---|---|
| wait-point compact at 80 k | saves 30.7 % | costs 1.3 % more | costs 11.0 % more |
| at 120 k | 28.7 % | 4.5 % | costs 8.4 % more |
| at 160 k | 25.1 % | 11.4 % | 3.7 % |
| at 200 k | 21.1 % | 11.5 % | 7.3 % |
| at 250 k | 17.3 % | 9.8 % | 7.1 % |
| at 300 k | 11.6 % | 6.8 % | 5.2 % |
| at 400 k | 1.5 % | 0.7 % | 0.5 % |
| hard cap at 120 k | 41.8 % | costs 99 % more | costs 826 % more |
| hard cap at 200 k | 32.1 % | 15.2 % | 6.2 % |
| hard cap at 250 k | 25.5 % | 13.8 % | 9.8 % |

With S = 113 000 a wait-point compact at 200 k runs 203 times in the week, with a median of 23
active minutes between two; a hard cap at 200 k 414 times, 17 minutes apart.

What this says:

1. **The saving of any threshold policy is half of what the first replay showed, or less**: 4–12 % for
   a wait-point compact at 160–250 k, against the 17–25 % read from the assumed 40 000.
2. **A threshold under about 160 k loses money, and a cap at or under the size after a compact
   loops**: the session is compacted, starts again above the cap and is compacted again. This is the
   measured form of the owner's objection to the 80 k cap.
3. **The larger lever is the fixed part.** About 70–110 k of every request is there before the
   conversation starts, after a compact and after a clear alike. A threshold cannot reach it;
   shortening what every session loads can, and it pays on every request, not only at a wake.
4. **A 300 k trigger** (the value the handoff package's per-class flag was asked to carry) sits at
   5–7 % in this table. It is not a loss, and it is not where the saving is.

What is NOT measured, and limits the above:

- 661 of the 720 compactions are from November, before the start-load clean-up of 2026-11-28. Since
  that day there are 7 compactions, 6 with an answer after them (first request: 98 145 for the one
  compacted from 281 k, median 178 381 for the five compacted from over 300 k). Too few to say the
  fixed part moved.
- What the fixed part consists of (system prompt, tools, rules, memory, re-attached files) is not
  broken down here.
- The replay keeps its other assumptions (the cache model, the same growth per request after a
  compact). What a compact costs in lost thread is still not measured.
- The clear figure is read from sessions whose first lines carry the handoff-reload mark; a session
  cleared by hand without a handoff is in the other group.

## What the fixed part of a request consists of, in this repository (2026-12-08)

The section above ends on the fixed part every request carries. The owner chose to have it broken
down before any threshold. Measured by a `sonnet` subagent, read-only; the character counts below
were checked again by the steering session with `wc -c`.

**Four headless runs**, one after the other, each `claude -p "Reply with the single word ok"
--output-format json --model sonnet`; the figure is input + cache write + cache read of the one
request:

| run | where | tokens |
|---|---|---|
| a | this repository | 72 086 |
| b | an empty directory (user settings only) | 34 328 |
| c | b with `--strict-mcp-config` and an empty MCP config | 32 623 |
| d | c with `--tools ""` | 8 064 |

So the repository adds 37 758 tokens to every request (a − b), the user-level MCP servers 1 705
(b − c), and the built-in tools together with the skill, agent and deferred-tool listings 24 559
(c − d; the flag removes all of them at once, so their split below is by character share).

**The parts.** Characters are measured (from the run's own transcript attachments and the files);
tokens are estimated at 2.8 characters per token, the ratio that a − b gives for the repository's
part. The same data calibrates the ratio, so the small remainder is not an independent check.

| part | characters | tokens (est.) | who can shorten it |
|---|---:|---:|---|
| always-loaded rule files, 9 | 51 864 | 18 500 | this repository |
| built-in tool definitions, 13 | 32 183 | 11 000 | nobody here (the runtime) |
| skills listing, 115 skills | about 30 000 | 10 700 | partly: project skills here, user skills by the owner |
| project `CLAUDE.md` | 29 709 | 10 600 | this repository |
| global `CLAUDE.md` | 12 184 | 4 400 | the owner |
| deferred tool names, 102 | 11 172 | 4 000 | the owner (connectors, plugins) |
| runtime system prompt and environment | about 8 100 | 3 700 | nobody here |
| MCP server instructions | 7 533 | 2 700 | the owner |
| memory index `MEMORY.md` | 7 336 | 2 600 | this repository's sessions |
| agent listing | about 4 400 | 1 500 | nobody here (3 project agents are about 330 characters) |
| SessionStart bus note | 1 473 | 500 | the bus project |
| sum | | about 70 200 | measured for run a: 72 086 |

The nine always-loaded rule files, largest first: `release-safety` 14 211 characters,
`capability-guide` 13 036, `model-routing` 5 642, `evidence-discipline` 5 500, `project-role` 4 149,
`cross-cutting-checklist` 3 287, `page-links` 2 448, `file-references` 2 338, `auto-answer-taught`
1 253. Eight more rule files carry `paths:` and load only on a match (21 500 characters, not in the
sum).

**This repository's own sessions, last 7 days** (150 sessions, first request): with a handoff
reloaded n 23, median 83 136 (p10 81 577, p90 88 432), all on Fable or Opus; without one n 127,
median 44 108, p90 80 699, and by model: Sonnet 63 sessions, median 44 282; GLM 38, 41 803; Opus 15,
80 833; Fable 7, 79 012. The handoff excerpt itself is about 3 000 tokens (Fable with and without).

What this says:

1. **More than half of this repository's fixed part is its own text**: 37 758 of 72 086 tokens, and
   of that the rule files and `CLAUDE.md` are about 29 000. Every request of every session here pays
   it, a steering session hundreds of times a day at cache-read weight and in full after each hour
   of idling.
2. **Two files are a quarter of the rule text and are reference tables**: `release-safety` and
   `capability-guide`, about 9 800 tokens together. A table read on demand (a skill, or `paths:`)
   costs nothing until it is needed. What must stay resident is the handful of lines that change
   behaviour when nobody looks them up.
3. **The runtime's own part is about 15 000 tokens** (tool definitions, system prompt, agent
   listing) and is not ours to change. The skills listing and the connector tool names, about
   14 700, are the owner's settings.

What is NOT measured:

- the split of c − d by a run (one more run would do it); no single file's exact token count;
- why this repository's Sonnet sessions start near 44 000 when the headless Sonnet run in the same
  tree carries 72 086 (headless runs started with trimmed settings are a likely part of that group;
  not checked);
- an interactive session's start (only `-p` runs were made), and any other repository;
- what dropping a rule from the resident set costs in behaviour. That is the risk of point 2, and a
  rule moved out of sight has failed here before (see the release-safety rule's own history).

Side effect of the measurement: four transcripts under the runtime's projects directory, one of them
in this repository's folder.

## The resident set shortened, and what it measured (2026-12-08, evening)

The owner's answer to the section above was to do it. Done inside this repository only; his own
settings (the skills listing, the connector tool names) are untouched.

| what | before | after |
|---|---:|---:|
| always-loaded instruction text, characters (`set_doctor.start_load.measure`) | 82 391 | 56 111 |
| of it `CLAUDE.md` | 30 038 | 25 421 |
| of it `release-safety` | 14 212 | 0 (loads on a matching read) |
| of it `capability-guide` | 13 037 | 5 586 |
| first request of a headless run here, tokens (run a above) | 72 086 | 65 183 |

The token figures are one run each, about two hours apart, so anything else that changed in the
session start between them is inside the difference. A run on the first version of the change read
64 725; the final one is 458 higher because one section went back in unchanged (below) and the
review added lines.

What moved, and how each move can be checked:

- **`CLAUDE.md`**: nine blocks of rationale, dated measurements and superseded wording moved
  verbatim to `docs/history/claude-md-moved-2026-12-08.md`; a short operative text stands in their
  place. A script made the move and asserted that every non-blank line of the old file is in the
  new file or in the record. The `Persistent Memory` section carries the `set-core:managed` marker
  and was left as it is: shortening it is a change of the deployed template, for every project.
- **`release-safety`**: the file is where it was (the scanner skips it by path), now with `paths:`
  frontmatter. The lines a session needs without looking anything up are a section of `CLAUDE.md`.
- **`capability-guide`**: the 39-row table is `docs/reference/capabilities.md`; the rule file is a
  one-line-per-capability index. `tests/unit/test_capability_index.py` fails when a row of the
  table has no line in the index; on its first run it found one.

**Is a moved rule still found when it is needed?** Three headless `sonnet` sessions in this
repository, each asked one question and told to name its source:

| question | what the answer needed | result |
|---|---|---|
| a history scrub with a backup tag: what goes wrong | a paragraph that is now only in the on-demand `release-safety` file | correct, and it named that file with line numbers |
| the config key and default of the hourly desk-start number | a row that is now only in the reference table | correct, named the table's line |
| a commit refused by the leak gate over a machine name: what to do, what never | the resident lines alone | correct in one turn, no file read |

Three probes show that the pointer works when the question names the subject. They do not show
what a session does when nothing prompts it to look: that is the case the resident lines are for,
and only use will show whether the right lines stayed.

A `sonnet` review of the change found no lost operative rule and three warnings, all fixed before
the commit: the index offered `fleet_desk_autostart on` as an equal choice; the new test keyed a
row on its bare command, so one `set-threads` line stood in for five rows; and a managed section
had been edited.

**The ratio in the table of parts above was too low.** It estimated tokens at 2.8 characters each.
Here 26 280 characters fewer gave 6 903 tokens fewer, 3.8 characters per token. So the rule files
and `CLAUDE.md` were nearer 21 000 tokens than 29 000 before the change, and are about 14 800 now.

What is left of the fixed part, largest first: the runtime's tool definitions and system prompt,
the skills listing and the deferred tool names (the owner's settings), `CLAUDE.md`.
