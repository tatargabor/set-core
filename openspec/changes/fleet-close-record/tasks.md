## 1. Closing record builder (core)

- [x] 1.1 `lib/set_orch/fleet/close_record.py`: `build(record_or_agent, reason, *, done_line=None)` returns `{focus, report, requests, open_work, cause?}`, each field `{value}` or `{unmeasured: reason}`; each source has its own timeout [REQ: every-close-writes-a-closing-record-at-the-moment-of-the-close]
- [x] 1.2 Focus from the bus registry, matched by session id; `no-focus-declared` / `registry-unreadable` [REQ: every-close-writes-a-closing-record-at-the-moment-of-the-close]
- [x] 1.3 Requests from the engagement store (`desk_mandate` == mandate id): held count, answered count, `answer_ts` list [REQ: a-close-that-cut-work-or-left-a-requester-unanswered-is-flagged]
- [x] 1.4 `open_work` only from a scope that names an OpenSpec change: unticked count from its `tasks.md` [REQ: open-work-is-copied-only-from-a-declared-scope]
- [x] 1.5 `cause` for `ended` and `gone`: the owner unit's `ExecMainStartTimestampMonotonic`, and the scope's `LoadState`/`ActiveState`/`Result` when loaded; `owner-restart` / `scope-exited` (with its Result) / `unmeasured` [REQ: an-ended-mandate-names-its-measured-cause]
- [x] 1.6 Unit tests for every field's measured and unmeasured branches; the owner-restart test is built from the 2026-12-04 timings (owner start, then ends 4–9 s later) [REQ: an-ended-mandate-names-its-measured-cause]

## 2. Mandate store and close paths (core)

- [x] 2.1 `MandateStore.end(..., closing=None)` and `end_missing(..., closing_for=callable)` store `ended.closing`; `_normalise`/`public` carry it; older records without it load unchanged [REQ: every-close-writes-a-closing-record-at-the-moment-of-the-close]
- [x] 2.2 `mandate_cli._done`: build with the done line before the stop (spec delta on fleet-work-agent-done) [REQ: a-work-agent-can-end-itself-with-a-done-step]
- [x] 2.3 `api/fleet_mandate.py` desk-quiet, `api/fleet_work.py` work-idle, `api/fleet.py` stopped and `end_missing`, `takeover.py` replaced, `idle_close.py`: pass the record [REQ: every-close-writes-a-closing-record-at-the-moment-of-the-close]
- [x] 2.4 Agents with no mandate: `fleet-closes.json` (mode 600, 30-day retention), written when a session-id agent leaves the listing and its scope is measured gone [REQ: an-agent-with-no-mandate-still-leaves-a-record]
- [x] 2.5 A test per close path asserting the record is present, at the close and before the stop; stash-and-rerun proves each test fails without the wiring [REQ: every-close-writes-a-closing-record-at-the-moment-of-the-close]

## 3. API and fleet screen (web)

- [x] 3.1 `GET /api/fleet/closes` (undismissed, flag computed at read time, resumable computed at read time) and `POST /api/fleet/closes/dismiss` (ids or all), dismissal stored server-side [REQ: the-fleet-screen-lists-closes-until-the-owner-dismisses-them]
- [x] 3.2 Fleet view: "Closed since you were last here" list, flagged first, grouped by project; focus, report, requests and cause per row; resume through the existing roster restore route; dismiss per row and all [REQ: the-fleet-screen-lists-closes-until-the-owner-dismisses-them]
- [x] 3.3 web unit tests for the flagging and ordering; `pnpm build`; look at the screen with real overnight data before calling it done [REQ: a-close-that-cut-work-or-left-a-requester-unanswered-is-flagged]

## 4. Close-out

- [x] 4.1 Log lines carry ids, reasons and flags only (a test that greps the record's text out of captured logs) [REQ: closing-records-are-never-logged]
- [ ] 4.2 `openspec validate fleet-close-record --strict`; verify; archive
- [x] 4.3 Reply to the requesting project with the shipped commit
