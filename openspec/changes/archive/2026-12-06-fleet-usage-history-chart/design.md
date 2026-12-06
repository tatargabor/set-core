## Context

The fleet header's usage strip (`web/src/components/FleetUsageStrip.tsx`) reads
`/api/usage/accounts` and draws each account's quota windows as bars. That is a reading of now.
The per-model history was measured by hand twice (`docs/research/token-usage-2026-11-28.md`,
`token-usage-2026-12-06.md`) with `docs/research/scripts/usage_scan.py`, which reads the Claude
Code transcripts: every assistant record carries `message.model` and `message.usage`.

Measured 2026-12-06 on the development machine:

- An 8-day cold scan with that script: 2 802 files, 103 755 requests, 17.7 s on one core. A
  24-hour scan: 453 files, 3.1 s.
- The script keys a request on `requestId` and found **zero** GLM requests in 8 days, while
  `grep` over the same files finds several thousand lines with a `glm-*` model. A GLM record has
  `message.id` and no `requestId` (34 lines, 18 distinct `message.id`, 0 with `requestId` in one
  sampled transcript). The fail direction is a false absence: GLM reads as unused.
- Cache writes always state their 5-minute and 1-hour parts (0 of 103 727 records with a cache
  write lacked the breakdown).

## Goals / Non-Goals

**Goals:**
- The owner sees, on the fleet header, how token usage moved over 1h / 6h / 24h / 7d and how it
  splits between model families, as a share of 100 % or as an amount.
- The figure is honest about what it is: a count from local transcripts, weighted by stated
  ratios, not the quota's own number.
- No new place where project-derived data is stored.

**Non-Goals:**
- A breakdown by project, session or agent.
- Replacing the account bars. They stay the default view.
- Money. The weights are ratios, and the legend says so.

## Decisions

### 1. The collector lives in the dashboard server, in memory, and is rebuilt at start
`lib/set_orch/usage/history.py` holds a `UsageHistory` class with the same life cycle as
`UsagePoller`: `start()` spawns one daemon thread, `snapshot(range)` reads under a lock, and the
route never triggers a scan. The server starts it next to the poller in `lib/set_orch/server.py`
and a failed start leaves `app.state.usage_history = None`.

*Why not a state file:* the transcripts are the source, a cold scan is under 20 s, and a persisted
aggregate needs the request keys persisted with it (otherwise a restart double-counts the last
file's tail). Nothing on disk also means nothing to leak and nothing to migrate.

*Why not reuse `gui/usage_calculator.py`:* it sums one window per call by re-reading every file,
has no buckets, and is imported by path to avoid the GUI package. The new module is headless and
incremental; the calculator is left as it is.

### 2. Storage shape
- `buckets: dict[int, dict[str, list[int]]]` — bucket start (epoch seconds, multiple of 300) →
  family → `[requests, input, cache_read, cache_write_5m, cache_write_1h, output]`.
- `seen: dict[str, tuple[int, int]]` — request key → (bucket start, largest output counted). A
  later line with a larger output adds the difference to the bucket the request was first put in.
- `files: dict[str, tuple[int, int]]` — path → (inode, offset after the last complete line). This
  map never leaves the object; the response carries none of it.
- `models: dict[str, set[str]]` — family → exact model names.

Eight days at the measured rate is about 100 k request keys and 2 304 buckets, a few tens of MB
at most.

### 3. Reading
A pass lists `**/*.jsonl` under the projects directory (`CLAUDE_CONFIG_DIR` honoured, default
`~/.claude/projects`), keeps files with mtime inside retention, and for each opens in binary,
seeks to the remembered offset, reads to the end, and processes up to the last `\n`. A line is
parsed only if it contains `"usage"` (a cheap pre-filter; the scan script uses `"type"`). Records
with `type != "assistant"` are skipped. The timestamp is parsed with `datetime.fromisoformat`
after replacing a trailing `Z`; a record with no parsable timestamp is skipped.

The first pass is the cold scan. `state` is `scanning` until it returns.

### 4. Range → bucket size, and alignment
| range | bucket | buckets |
|---|---|---|
| 1h | 5 min | 12 |
| 6h | 15 min | 24 |
| 24h | 30 min | 48 |
| 7d | 3 h | 56 |

Buckets are aligned to multiples of the bucket size in epoch seconds; the range ends with the
bucket that contains now (so the last bar is the period in progress) and starts `n − 1` buckets
earlier. The browser renders the times in local time.

### 5. Families and the weighted unit
Family = first of `opus, sonnet, haiku, fable, glm` contained in the lower-cased model name, else
`other`. The response's family order is `opus, sonnet, fable, haiku, glm, other` (largest
expected first, GLM and other last).

`weighted = input + 0.1·cache_read + 1.25·cw5 + 2·cw1h + 5·output` — the ratios both research
documents use. They are price ratios inside one model and say nothing across models; the
alternative, a per-model price, would claim to know how the subscription counts, which is not
measured. The detail states the weights and offers raw tokens beside them. Weighted is the
default unit, because raw tokens are about two thirds cache reads and would show context size,
not spend.

### 6. The chart is plain SVG computed by a pure function
`web/src/lib/fleetUsageHistory.ts` holds the types, `familyColor`, `formatTokens`,
`rangeShares(history, unit)` and `layoutStacks(history, { scale, unit, width, height })`, which
returns rectangles. `web/src/components/FleetUsageChart.tsx` draws them, in two sizes: compact
(header line, 220 × 20 px) and detail (640 × 200 px plus axes).

*Why not recharts:* its `ResponsiveContainer` renders nothing in jsdom, so the geometry — which
is where "an empty bucket drawn as a full bar" would live — could not be tested. A pure layout
function can.

Colours: opus `#338ced`, sonnet `#00a888`, fable `#9887ef`, haiku `#e24d8b`, glm `#0aac23`,
other `#878a98` (grey on purpose). No red, no amber. The five hues were validated as a set for
the stacking order on the page ground: worst adjacent colour-blind separation ΔE 10.1, worst
normal-vision ΔE 19.4, all above 3:1 contrast. The first draft reused `MODEL_COLOR` from
`TokenChart.tsx` (blue, green, grey) and failed the lightness, chroma and normal-vision checks.
On the raised surface of the detail two hues fall just under 3:1, so the detail's plot area is
drawn on the page ground.

### 7. Where the switch and the controls sit
`FleetUsageStrip` gains a `view` state (`bars` | `chart`) read from and written to
`localStorage` under `fleet.usage.view`; range, scale and unit under `fleet.usage.chart.*`.
The view control is the first element of the strip in every state. In the chart view the strip
renders: the control, the compact chart (a button), the legend (`opus 62 · sonnet 30 …`), the
range chips, the scale switch, then the existing marks group unchanged. The accounts request
keeps its 30 s interval in both views; the history request runs only in the chart view.

The detail is absolutely positioned under the header (`absolute right-4 top-full z-20`, the same
anchor as the accounts detail), with a Close button and an Escape handler. The chevron that
opens the accounts detail is shown in the bars view only.

### 8. Who writes the code
Per the model-routing rule: the two bounded pieces (the collector with its tests, the layout
library with its tests) go to GLM-5.3, each diff reviewed on `sonnet` before commit. The strip
change and the visual check are done in the steering session.

## Risks / Trade-offs

- **A cold scan after every dashboard restart** → about 20 s of `scanning`, stated on the chart;
  the pass runs on its own thread and delays nothing else.
- **Resumed sessions repeat requests in a new file** → the global `seen` map; held in a test.
- **The weighted unit reads as quota** → the detail names it an assumption with its weights, and
  the spec forbids calling it quota or cost.
- **A request's later lines land after its bucket was dropped** → impossible inside retention;
  beyond it the key is pruned with the bucket.
- **Header width** → the chart view is narrower than the bars view with three Claude accounts;
  checked by looking at it at 1280 px.
- **B-272 / B-285 records** — a GLM subagent of a fleet-started agent was recorded under an
  Anthropic model name until the agent owner restarted on 2026-12-06. Those records count as
  `sonnet` here and leave the 7d range by 2026-12-14. The collector cannot tell them apart; the
  bug register entries say why.

- **A transcript rewritten in place** (same inode, longer than the remembered position) is not
  detected: the next read starts mid-line and what was rewritten before the position is not read.
  Claude Code appends to a transcript; nothing measured here rewrites one. Left as it is — a
  content hash per file would cost a read of every file on every pass.
- **`start()` after `stop()`** can leave two threads if the first is mid-pass (the join gives up
  after 5 s). The server starts the collector once and stops it at shutdown, so this path does
  not run.

## Migration Plan

None. The route and the view are additive. The dashboard service must be restarted for the
collector to run; a shipped commit is not a running system.

## Open Questions

None blocking. A project or session dimension was left out on purpose; it would need the
confidentiality boundary answered first.
