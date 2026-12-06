## 1. The collector (`lib/set_orch/usage/history.py`)

- [ ] 1.1 `family_of(model)` and the family order; skip a missing or `<synthetic>` model; remember exact model names per family [REQ: token-counts-are-collected-per-bucket-and-model-family]
- [ ] 1.2 `UsageHistory.ingest_line()`: an assistant record with `message.usage` adds its counts to the 5-minute bucket of its timestamp, with the cache write split into its 5-minute and 1-hour parts [REQ: token-counts-are-collected-per-bucket-and-model-family]
- [ ] 1.3 Request key `requestId`, else `message.id`; a larger later `output_tokens` adds the difference; a record with neither key is counted in `unkeyed` and not in a bucket [REQ: one-request-is-counted-once]
- [ ] 1.4 `scan_once()`: list the transcripts inside retention, read each from its remembered offset to the last complete line, restart a file that shrank or changed inode, skip an unreadable file, prune buckets and keys older than 8 days [REQ: a-pass-reads-only-what-was-appended]
- [ ] 1.5 `start()` / `stop()` with one daemon thread and a 60 s interval; `state` is `scanning` until the first pass returned; a failed pass keeps the counts and records the error [REQ: still-reading-is-not-the-same-as-nothing-spent]
- [ ] 1.6 `snapshot(range)`: bucket size per range, alignment, every bucket of the range present, per-family figures with `raw` and `weighted`, range totals, families present in fixed order, model names, weights, state fields [REQ: the-endpoint-answers-for-a-named-range]
- [ ] 1.7 No path, project name or session id in the object's public output; nothing written to disk [REQ: the-collector-holds-counts-only]
- [ ] 1.8 `tests/unit/test_usage_history.py`: one test per scenario of the `usage-history` spec that the collector owns, each run once with the code stashed by pathspec to show it fails without it [REQ: one-request-is-counted-once]

## 2. The endpoint and the server wiring

- [ ] 2.1 `GET /api/usage/history` in `lib/set_orch/api/usage.py`: `range` validated to the four values (422 otherwise), default `24h`, answers from `app.state.usage_history`, `not-running` shape when it is absent [REQ: the-endpoint-answers-for-a-named-range]
- [ ] 2.2 Start the collector beside the usage poller in `lib/set_orch/server.py`; a failed start sets `app.state.usage_history = None` and logs it [REQ: still-reading-is-not-the-same-as-nothing-spent]
- [ ] 2.3 `tests/unit/test_usage_history_api.py`: default range, unknown range, `scanning`, `not-running`, and the response text not containing the transcript directory's name [REQ: the-collector-holds-counts-only]

## 3. The chart library (`web/src/lib/fleetUsageHistory.ts`)

- [ ] 3.1 Types of the endpoint's answer, the family order and `familyColor` (no red, no amber), `formatTokens` with k and M [REQ: the-chart-draws-each-period-as-one-stack-by-model-family]
- [ ] 3.2 `rangeShares(history, unit)`: each present family's whole-percent share of the range total [REQ: the-chart-draws-each-period-as-one-stack-by-model-family]
- [ ] 3.3 `layoutStacks(history, { scale, unit, width, height })`: rectangles per bucket and family; share scale fills a non-empty bucket and draws nothing for an empty one; amount scale is against the largest bucket total [REQ: the-chart-draws-each-period-as-one-stack-by-model-family]
- [ ] 3.4 `chartState(history, lastError, readAt)`: `unavailable`, `scanning`, `quiet`, `ready`, and the stale time after a failed re-read [REQ: the-chart-says-when-it-is-not-a-measurement]
- [ ] 3.5 `web/tests/unit/fleetUsageHistory.test.ts`: the share, amount, empty-bucket, legend and state scenarios [REQ: the-chart-draws-each-period-as-one-stack-by-model-family]

## 4. The chart component and the strip

- [ ] 4.1 `web/src/components/FleetUsageChart.tsx`: the compact SVG chart as a button, the legend, the range chips and the scale switch, each with a `data-fleet-usage-chart-*` attribute [REQ: the-range-and-the-scale-are-chosen-on-the-strip]
- [ ] 4.2 The history read: on entering the chart view, on a range change, every 30 s; not at all in the bars view; a failed re-read keeps the last answer [REQ: the-range-and-the-scale-are-chosen-on-the-strip]
- [ ] 4.3 The floating detail: larger chart with time and value axes, hover figures per bucket, the family table (model names, total, share, requests), the unit switch, the weights note, Close and Escape [REQ: the-detail-floats-and-gives-the-figures]
- [ ] 4.4 The four not-a-measurement states drawn as the spec says [REQ: the-chart-says-when-it-is-not-a-measurement]
- [ ] 4.5 `FleetUsageStrip.tsx`: the view control first in every state, `view` / range / scale / unit remembered in `localStorage`, the chart in the bars' place, the accounts chevron in the bars view only [REQ: the-strip-switches-between-the-account-bars-and-the-usage-chart]
- [ ] 4.6 The marks group rendered in both views, the accounts read running in both [REQ: the-chart-view-never-hides-a-failure-of-the-accounts]
- [ ] 4.7 `web/tests/unit/fleetUsageChart.test.tsx` and additions to `fleetUsageStrip.test.tsx`: switching, reload, first visit, range choice, no history read in the bars view, Escape, the marks in the chart view [REQ: the-chart-view-never-hides-a-failure-of-the-accounts]

## 5. Verification

- [ ] 5.1 Every GLM-written diff reviewed on `sonnet` (`set-verdict code-reviewer`) and the findings fixed before its commit [REQ: one-request-is-counted-once]
- [ ] 5.2 `tests/unit/test_usage_*.py` and the web unit suite pass; `pnpm build` in `web/` (`tsc -b`) passes [REQ: the-endpoint-answers-for-a-named-range]
- [ ] 5.3 The live endpoint against the hand scan: `range=24h` totals per family within 2 % of `docs/research/scripts/usage_scan.py 24` re-keyed with the `message.id` fallback, and GLM is non-zero when the transcripts hold GLM lines [REQ: one-request-is-counted-once]
- [ ] 5.4 Visual check in the browser on the running fleet screen: both views, all four ranges, both scales, the detail open and closed, at 1280 px; say what is seen [REQ: the-detail-floats-and-gives-the-figures]
- [ ] 5.5 Restart the dashboard service so the collector runs, and confirm with its start time that the running process holds the new code [REQ: still-reading-is-not-the-same-as-nothing-spent]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN one sonnet and one glm request fall in one 5-minute bucket THEN the bucket holds each under its family and glm's names include `glm-5.3` [REQ: token-counts-are-collected-per-bucket-and-model-family, scenario: two-models-in-one-bucket]
- [ ] AC-2: WHEN a record's model is `some-new-model` THEN its counts land under `other` with that name [REQ: token-counts-are-collected-per-bucket-and-model-family, scenario: an-unknown-model-name]
- [ ] AC-3: WHEN a record's model is `<synthetic>` THEN no bucket changes [REQ: token-counts-are-collected-per-bucket-and-model-family, scenario: a-synthetic-record]
- [ ] AC-4: WHEN three lines share one `requestId` THEN the bucket holds the cache-read figure once and one request [REQ: one-request-is-counted-once, scenario: three-lines-of-one-request]
- [ ] AC-5: WHEN a second file repeats a request THEN it is counted once [REQ: one-request-is-counted-once, scenario: the-same-request-in-two-files]
- [ ] AC-6: WHEN two lines carry `message.id` `msg_X`, model `glm-5.3` and no `requestId` THEN glm holds one request [REQ: one-request-is-counted-once, scenario: a-record-without-a-request-id]
- [ ] AC-7: WHEN a record has usage and no key THEN no bucket changes and the unkeyed count is 1 [REQ: one-request-is-counted-once, scenario: a-record-with-no-key]
- [ ] AC-8: WHEN a line is appended between two passes THEN the second pass adds exactly that request [REQ: a-pass-reads-only-what-was-appended, scenario: a-line-appended-between-two-passes]
- [ ] AC-9: WHEN the last line has no newline THEN it is not counted until the newline is there, and then once [REQ: a-pass-reads-only-what-was-appended, scenario: a-line-still-being-written]
- [ ] AC-10: WHEN a file is shorter than its remembered position THEN it is read from the start without double counting [REQ: a-pass-reads-only-what-was-appended, scenario: a-truncated-file]
- [ ] AC-11: WHEN one transcript cannot be opened THEN the others are read and the pass completes [REQ: a-pass-reads-only-what-was-appended, scenario: an-unreadable-file]
- [ ] AC-12: WHEN transcripts live under a directory named after a project THEN the response text does not contain that name [REQ: the-collector-holds-counts-only, scenario: the-response-s-shape]
- [ ] AC-13: WHEN the endpoint is read with no `range` THEN the answer is for `24h` with `bucket_seconds` 1800 and 48 buckets [REQ: the-endpoint-answers-for-a-named-range, scenario: the-default-range]
- [ ] AC-14: WHEN nothing was counted between two buckets with requests THEN the bucket between them is present with no family figures [REQ: the-endpoint-answers-for-a-named-range, scenario: an-empty-bucket-inside-the-range]
- [ ] AC-15: WHEN the endpoint is read with `range=30d` THEN the status is 422 [REQ: the-endpoint-answers-for-a-named-range, scenario: an-unknown-range]
- [ ] AC-16: WHEN a bucket holds input 100, cache read 1000, 5-minute write 200, 1-hour write 300, output 10 THEN `weighted` is 1100 and `raw` is 1610 [REQ: the-endpoint-answers-for-a-named-range, scenario: the-weighted-figure]
- [ ] AC-17: WHEN the endpoint is read during the first pass THEN the status is 200 and `state` is `scanning` [REQ: still-reading-is-not-the-same-as-nothing-spent, scenario: before-the-first-pass-finished]
- [ ] AC-18: WHEN the collector failed to start THEN the status is 200, `state` is `not-running`, and no family is listed [REQ: still-reading-is-not-the-same-as-nothing-spent, scenario: no-collector]
- [ ] AC-19: WHEN a pass raises after an earlier one finished THEN `state` stays `ready`, the counts stay, and the error is named [REQ: still-reading-is-not-the-same-as-nothing-spent, scenario: a-pass-failed-after-an-earlier-one-succeeded]
- [ ] AC-20: WHEN the view control is activated in the bars view THEN the chart replaces the bars on the same line and the header's height is unchanged [REQ: the-strip-switches-between-the-account-bars-and-the-usage-chart, scenario: switching-to-the-chart]
- [ ] AC-21: WHEN the chart view with 7d was chosen and the page reloads THEN the strip shows the chart with 7d [REQ: the-strip-switches-between-the-account-bars-and-the-usage-chart, scenario: a-reload]
- [ ] AC-22: WHEN nothing is remembered THEN the strip shows the account bars [REQ: the-strip-switches-between-the-account-bars-and-the-usage-chart, scenario: a-first-visit]
- [ ] AC-23: WHEN the account request has not answered and the chart view is chosen THEN the chart is shown from the history endpoint alone [REQ: the-strip-switches-between-the-account-bars-and-the-usage-chart, scenario: the-account-measurement-has-not-arrived]
- [ ] AC-24: WHEN a bucket holds 300 opus and 100 sonnet in the share scale THEN its bar fills the height, three quarters opus and one quarter sonnet [REQ: the-chart-draws-each-period-as-one-stack-by-model-family, scenario: the-share-scale]
- [ ] AC-25: WHEN a bucket's total is 400 and the largest is 800 in the amount scale THEN its bar is half the height [REQ: the-chart-draws-each-period-as-one-stack-by-model-family, scenario: the-amount-scale]
- [ ] AC-26: WHEN a bucket holds no usage in the share scale THEN nothing is drawn for it [REQ: the-chart-draws-each-period-as-one-stack-by-model-family, scenario: an-empty-bucket-in-the-share-scale]
- [ ] AC-27: WHEN the range is 75 % opus and 25 % sonnet THEN the strip names opus 75 % and sonnet 25 % and no other family [REQ: the-chart-draws-each-period-as-one-stack-by-model-family, scenario: the-legend]
- [ ] AC-28: WHEN the reader chooses 7d THEN the endpoint is read with `range=7d` and 7d is marked [REQ: the-range-and-the-scale-are-chosen-on-the-strip, scenario: choosing-a-range]
- [ ] AC-29: WHEN the bars are shown THEN the history endpoint is not read [REQ: the-range-and-the-scale-are-chosen-on-the-strip, scenario: the-bars-view]
- [ ] AC-30: WHEN the compact chart is clicked THEN the detail is shown above the page and nothing moves or resizes [REQ: the-detail-floats-and-gives-the-figures, scenario: opening-the-detail]
- [ ] AC-31: WHEN the detail is open and Escape is pressed THEN it closes [REQ: the-detail-floats-and-gives-the-figures, scenario: closing-with-escape]
- [ ] AC-32: WHEN the unit is switched to raw THEN the chart, the shares and the totals use the raw counts [REQ: the-detail-floats-and-gives-the-figures, scenario: switching-the-unit]
- [ ] AC-33: WHEN the reader points at a bucket in the detail THEN its start time and each family's amount are shown [REQ: the-detail-floats-and-gives-the-figures, scenario: pointing-at-a-bucket]
- [ ] AC-34: WHEN the endpoint answers `scanning` THEN a still-reading mark is shown beside the chart [REQ: the-chart-says-when-it-is-not-a-measurement, scenario: still-scanning]
- [ ] AC-35: WHEN the first read fails THEN one unavailable mark is shown in place of the chart and the view control works [REQ: the-chart-says-when-it-is-not-a-measurement, scenario: the-endpoint-does-not-answer]
- [ ] AC-36: WHEN a read fails after a chart was drawn THEN the chart stays, marked with its read time [REQ: the-chart-says-when-it-is-not-a-measurement, scenario: a-later-read-fails]
- [ ] AC-37: WHEN the state is `ready` and the range is empty THEN the view says nothing was recorded and draws no bar [REQ: the-chart-says-when-it-is-not-a-measurement, scenario: a-quiet-range]
- [ ] AC-38: WHEN the chart view is shown and an account holds a critical window THEN the critical mark and count are visible [REQ: the-chart-view-never-hides-a-failure-of-the-accounts, scenario: a-critical-window-while-the-chart-is-shown]
- [ ] AC-39: WHEN the chart view is shown and a later measurement reports a silent account THEN the did-not-answer mark appears with 1 [REQ: the-chart-view-never-hides-a-failure-of-the-accounts, scenario: an-account-stops-answering-while-the-chart-is-shown]
