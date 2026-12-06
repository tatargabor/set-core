## Why

The fleet header shows how much of each account's quota is spent **right now**. It cannot show
how the spend moved over the last hour, day or week, or which model took it. The owner asked for
this on 2026-12-06 (dictated): *„lássam, miközben dolgozok, hogy éppen hogyan alakul a token
felhasználásom, nem csak egy adott időpont … hanem úgy egyébként intervallumban"*, and *„hogy
éppen melyik modell eszik mennyit"*. Until now that answer needed a hand-run research script
(`docs/research/scripts/usage_scan.py`) and a table written by an agent.

## What Changes

- A headless collector reads the Claude Code transcripts on this machine and keeps token counts
  per 5-minute bucket and model family (opus, sonnet, fable, haiku, glm, other) for the last 8
  days. It holds counts only: no project name, no path, no message text. It is rebuilt from the
  transcripts at server start and persists nothing.
- `GET /api/usage/history?range=1h|6h|24h|7d` answers from that collector, with a state that
  keeps "still reading" apart from "nothing was spent".
- The fleet header's usage strip gets a view switch: the account bars, or one stacked chart of
  the same period in the same place. The chart has a range selector (1h, 6h, 24h, 7d) and a scale
  switch (share of 100 %, or token amount). A click opens a larger floating chart with a time
  axis, per-model totals and a unit switch (price-weighted or raw tokens).
- The strip's failure marks (critical, no figures, did not answer, stale) stay visible in the
  chart view.

## Capabilities

### New Capabilities
- `usage-history`: token counts over time per model family, collected from the local transcripts
  and served by one read-only endpoint.
- `fleet-usage-chart`: the chart view of the fleet header's usage strip — the view switch, the
  compact chart, its range and scale controls, and the floating detail.

### Modified Capabilities

- `fleet-repo-sync`: the header chip is an icon and a count; the age of the measurement and the
  words "not measured" move to its title. Asked for by the owner on the built screen, together
  with compacting the relation-map chip (which no spec words) and dropping the chart's legend
  from the header's line.

`fleet-usage-bars` keeps every requirement; the bars are still the default view, and the rule
that the compact state never hides a failure is restated for the chart view in
`fleet-usage-chart`.

## Impact

- New: `lib/set_orch/usage/history.py`, a route in `lib/set_orch/api/usage.py`, the collector's
  start in `lib/set_orch/server.py`.
- New: `web/src/lib/fleetUsageHistory.ts`, `web/src/components/FleetUsageChart.tsx`.
- Changed: `web/src/components/FleetUsageStrip.tsx` (the view switch and the chart slot).
- Reads `~/.claude/projects/**/*.jsonl`. Measured 2026-12-06: an 8-day cold scan is 2 802 files,
  103 755 requests, 17.7 s on one core, so the first answer after a server start arrives within
  about 20 s and later passes read only appended bytes.
- No new dependency. The chart is drawn as plain SVG; `recharts` is not used for it.
