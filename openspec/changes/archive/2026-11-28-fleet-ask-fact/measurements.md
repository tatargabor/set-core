# Measurements — who wakes whom, and what it costs (2026-11-28)

Sources, all local and read-only: the bus ledger (`~/.local/share/set-agent-comm/stats/*.jsonl`,
decisions and deliveries, window 2026-08-11 → 2026-11-28, 25 621 records), the bus channels (entry
headings and texts), the fleet's mandate and engagement stores
(`~/.local/state/set-core/fleet-{mandates,engagements}.json`), and the session transcripts (API
usage per request, deduplicated by `requestId`). The scripts live in the session scratchpad; this
file keeps the figures and how each was taken. Project names are replaced by roles.

## M1 — deliveries per day rose about fourfold when desks arrived

Ledger `k: wake` records per day: typically 5–50 per day in Aug–Oct. Since desks started
(2026-11-23): 144, 73, 71, 89, 159, 156 per day. Last 7 days: 764 deliveries — REQUEST 294,
ANSWER 243, FACT 141, QUESTION 33, 53 whose entry is no longer on disk.

## M2 — a delivery re-reads the woken session's whole context

For 450 of the 764 deliveries the woken session's transcript was found: the first API call after
the delivery read a median **169 k** tokens of context (p90 330 k; sum 87.7 M). The other 314
could not be joined, so the true total is higher. FACT deliveries: 64 measured, 12.2 M.

## M3 — desk cold starts

114 desk mandates in 5 days, all Opus 5.5 at high effort. The first call of a desk read a median
of **81 k** tokens (min 49 k, max 108 k) of session-start context. 74 desks served one engagement
or none. 4 served none.

Session-start composition of one desk (attachment sizes in the transcript, JSON characters):
project instructions (CLAUDE.md + rules) ~124 k, skill listing ~70 k (139 skills; ~30 k
characters of listing text), deferred-tool list ~24 k, MCP instructions ~16 k, agent listing
~12 k. First call: 46 k cache-write + 28 k cache-read.

Trigger of the cold start: `ask` 70 (47 served ≤ 1), `room` 40 (23 served ≤ 1). Room-triggered
starts by asker: the owner's own agent 12, others 1–6 each.

## M4 — the fan-outs that started desks

- 18:33 and 18:43: the owner's agent posted 30 REQUESTs into 14 relation rooms. These were
  stop-and-continue notices during an overload, one marked "No ack needed". Room adoption
  started about a dozen desks between 18:40 and 18:48.
- 19:26: one "work applied, thanks" report went to three projects through `set-fleet-ask`.
  Two desks were cold-started. One live session was woken (234 k context). Both desks answered
  "nothing to do", and each answer woke the reporter (about 470 k context each).

## M5 — desk restarts after the quiet close

95 restarts. The previous desk of the same project ended by `desk-quiet` 76 times. The next desk
started within 5 / 10 / 15 / 30 / 60 minutes of the previous close in 11 / 15 / 22 / 32 / 38
cases. The median gap was 174 minutes. The median desk lifetime was 22.7 minutes. The quiet
window is 5 minutes, set by the owner on 2026-11-24.

## M6 — the same entry delivered twice to the same seat

72 of 764 deliveries in 7 days: 66 announced → blocked, 6 blocked → announced. The gap was a
median 23 s, p90 986 s. The woken seat posted in that room between the two deliveries only 9 of
72 times. The second deliveries re-read 9.7 M tokens (measured subset). This is owned by the bus.
It was reported to it on 2026-11-28.

## M7 — a cleared session has no seat for `set-fleet-ask`

After `/clear` the session id is new, while the bus seat keeps the old one (B-260).

## M8 — what the cold-started desks actually did (GLM classification, 178 of 180 engagements)

Each request and its reply were classified by GLM (`glm-5.3-flash`, four batches, lean
`set-glm -p`). Of 108 cold starts: **action 60, answer 28** — real work — and broadcast 12, report
4, duplicate 1, unknown 3. The 12 broadcasts are all the 18:33/18:43 notices. Before 2026-11-28 only
3 cold starts were waste. So most desk starts earn their cost. The waste concentrates in fan-outs
and closers, which is what the `--fact`, `--quiet` and fan-out hold address. This corrects M3:
"74 served one engagement or none" is not a count of waste.

## M9 — batching, replayed

GLM judged 78 of 180 requests deferrable (could have waited a day), 47 of 110 cold starts among them.
If every deferrable request had been batched per target and day: **109 → 97 cold starts (−11 %)**.
The upper bound that assumed every request deferrable (110 → 61) is not the expected effect. The
fan-out hold alone (≥ 5 rooms / 300 s) would have held exactly the 12 broadcast desks and no
real-work request. At 4 rooms it would have held 3 real ones.

## M10 — where Opus spend goes (7 days, price-weighted, deduplicated by request)

Opus 77 % of the weighted total (GLM 6.5 %). Within Opus: cache read 75 %, cache write 14 %, output
11 %. By the context size at the call: < 100 k 4.8 %, 100–200 k 28 %, **200–400 k 61 %**, > 400 k 6 %.
Desks are ~8 % of the week (cache read 0.94 B of 10.7 B). Text tool results of 20 k chars or more are
only 7 % of all tool-result text. The context is built from many small steps, so routing big
reads to GLM is a small lever. Desk model routing would reach at most the 9–16 simple desk starts
(< 1.5 % of the total). It was not built.

## M11 — session-start load

Median first-request context of an Opus session, 7 days: set-core 84 k, studio 99 k, a meeting
engine 108 k, the owner's copilot 53 k. One studio start: instructions ~126 k chars, skill listing
37 k, SessionStart hook output 26 k (mostly `watchPaths`, not context), deferred tools 17 k, agent
listing 10 k. Rules with `paths:` frontmatter load lazily (marker test). `globs:` is ignored (B-261).
Path-scoping three of set-core's own rules: 62 016 → 58 363. The six web rules: +14 968 with
`globs:`, 0 with `paths:`.
