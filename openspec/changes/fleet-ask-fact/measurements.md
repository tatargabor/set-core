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
