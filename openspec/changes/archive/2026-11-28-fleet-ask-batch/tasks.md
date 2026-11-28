## 1. Engagement record (Layer 1: `lib/set_orch/fleet/engagement.py`)

- [x] 1.1 `held` state, `hold_mode` / `hold_until` fields, `hold()` (open as held), `mark_sent` keeps `held`, `release()` held→open, `flush(project)` sets due now, `next_flush()` from `fleet_batch_flush_at` [REQ: a-batched-request-is-sent-now-and-held]
- [x] 1.2 `refresh()` also answers held engagements from a linked reply [REQ: a-held-request-is-visible-and-answerable]
- [x] 1.3 Fan-out detection in `room_requests` / `adopt_room_requests`: ≥5 relation rooms from one asker within 300 s → adopted as `held` (`fanout`) [REQ: a-raw-fan-out-is-held-not-started]
- [x] 1.4 Tests: bound not counted, desk not kept alive, release/flush, fan-out at 5 and not at 4, answered while held [REQ: a-raw-fan-out-is-held-not-started]

## 2. Round, API, CLI

- [x] 2.1 `takeover.py`: `_unclaimed` accepts a desk-less `ask` record [REQ: held-requests-are-released-together-when-due]
- [x] 2.2 `takeover_round`: release held→open for projects with a live desk, and due ones, before the claim pass [REQ: a-held-request-goes-to-a-live-desk-at-once]
- [x] 2.3 API: `POST /api/fleet/engagements/hold`, `POST /api/fleet/engagements/flush`; `/sent` keeps `held`; the map shows `held` [REQ: a-flush-releases-a-project-s-held-requests-now]
- [x] 2.4 `ask_cli`: `--batch [daily|release]`, `--flush <project>`; `--list` shows `held` and the release time [REQ: a-batched-request-is-sent-now-and-held]
- [x] 2.5 Tests for the round (one start for three due, assign to a live desk), the API and the CLI [REQ: held-requests-are-released-together-when-due]

## 3. Telling agents, and checking

- [x] 3.1 Mandate context and project role rule: when to use `--batch` and `--flush` [REQ: a-batched-request-is-sent-now-and-held]
- [x] 3.2 Every new test fails with the change taken out; fleet test subset compared before/after [REQ: a-held-request-is-visible-and-answerable]
- [x] 3.3 Live: a `--batch` request from this session is `held` on the map (visual check in the browser), `--flush` releases it [REQ: a-held-request-is-visible-and-answerable] — done 2026-11-28 20:03, after `set-web` was restarted: a held record (written straight to the store, so no bus traffic) showed on the relation map as the edge "held · 20s". Its detail read "Held (daily): it goes to the project's desk at 11/29/2026, 9:00:00 AM, or at once when that desk is live", and it opened as an overlay. Map counts `held: 1`, then withdrawn → `held: 0`. The flush path is covered by unit tests only.

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a request is sent with `--batch daily` THEN it is on the bus, the engagement is `held` with the next flush time, and no resolution ran [REQ: a-batched-request-is-sent-now-and-held, scenario: a-batched-update]
- [x] AC-2: WHEN the asker is at its open bound THEN a `--batch` request is still recorded `held` [REQ: a-batched-request-is-sent-now-and-held, scenario: batching-does-not-use-up-the-bound]
- [x] AC-3: WHEN the project's desk is live THEN the next round assigns the held request to it and starts nothing [REQ: a-held-request-goes-to-a-live-desk-at-once, scenario: the-desk-is-already-running]
- [x] AC-4: WHEN three requests for one desk-less project are due in one round THEN one desk is started and all three are assigned to it [REQ: held-requests-are-released-together-when-due, scenario: three-updates-for-one-project-at-the-flush-time]
- [x] AC-5: WHEN `--flush <project>` runs with two held THEN both become due [REQ: a-flush-releases-a-project-s-held-requests-now, scenario: flush-at-release-time]
- [x] AC-6: WHEN one seat posts REQUESTs into twelve relation rooms within two minutes THEN all are adopted `held` (`fanout`) [REQ: a-raw-fan-out-is-held-not-started, scenario: a-notice-to-twelve-projects]
- [x] AC-7: WHEN one seat posts into four relation rooms THEN they are adopted `open` [REQ: a-raw-fan-out-is-held-not-started, scenario: a-request-to-four-projects]
- [x] AC-8: WHEN a held request is answered with a linked reply THEN it is `answered` and no desk is started for it [REQ: a-held-request-is-visible-and-answerable, scenario: answered-while-held]
