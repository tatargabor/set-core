## 1. Implementation

- [x] 1.1 `auto_answer.away_until` / `away_after_s` keys, `away_until()` (time-boxed, unparseable = not away), `defer_text()` for ask and continuation [REQ: an-unanswerable-call-is-deferred-while-the-owner-is-away]
- [x] 1.2 Worker: `defer_at` computed for an unallowed call, not for permission or never-rule calls; post line and `defer_at` field; deferral written in the watch loop; `deferred` outcome; verdict kept/dropped like a written answer [REQ: an-unanswerable-call-is-deferred-while-the-owner-is-away]

## 2. Tests

- [x] 2.1 Deferral after the wait, no option chosen, post line, log, writer; owner first; not away; past; unparseable; permission; never rule; answerable unchanged; continuation woken; done continuation closed [REQ: an-unanswerable-call-is-deferred-while-the-owner-is-away]
- [x] 2.2 The auto-answer and continuation suites pass [REQ: an-unanswerable-call-is-deferred-while-the-owner-is-away]

## 3. Rollout

- [x] 3.1 Switch it on for the night of 2026-12-05 and check that the running worker picks it up [REQ: an-unanswerable-call-is-deferred-while-the-owner-is-away]
