## 1. The modes and the cap

- [x] 1.1 `autostart_mode`, `takeover_may_start`, `autostart_max_per_hour` in `lib/set_orch/fleet/desk.py`; unset and unknown words read as `bounded`
- [x] 1.2 `DeskResolver.resolve`: `off` refuses, `bounded` refuses a takeover start and a start at the cap (`autostart-cap`), an unreadable count is `unmeasured`; `on` unchanged
- [x] 1.3 The takeover watch starts and replaces only when `takeover_may_start()`
- [x] 1.4 Tests: modes, cap, window, what counts, live desk in every mode, takeover in `bounded`; with the cap check and the takeover gate disabled the new tests fail

- [x] 1.5 `fleet_desk_autostart_exempt`: listed projects skip the cap and are not counted (owner, 2026-12-08); tests, and they fail with the two checks removed

## 2. On the owner's machine

- [x] 2.1 `fleet_desk_autostart bounded`, the dashboard service restarted, the first takeover round read: no start
- [x] 2.2 After a working day: desk starts per hour from the agent owner's log never above the cap; no start with an `unclaimed for` line
  - Measured 2026-12-08 19:52 from the mandate store (`fleet-mandates.json`: `kind == desk`, `source == start`, `declared_at` since 2026-12-07 20:00): 15 desk starts in 24 hours; the most in any rolling 60 minutes is 3 for the projects the cap counts (from 11:30:42), 4 with the one exempt project. Cap 3 (default), mode `bounded`. In the dashboard service's journal: 0 `unclaimed for` lines, 0 `autostart-cap`, 0 `autostart-off`.
  - Limits of the measurement: the start line is written by the dashboard service, not by the agent owner, and its journal begins at that service's restart at 12:19 on 2026-12-08, so the three zero counts cover 7.5 of the 24 hours (5 of the 15 starts). A refusal leaves no mandate, so the store cannot show one for the earlier hours.

## 3. What agents are told

- [x] 3.1 The generated project role rule ("Reaching other projects") says a request starts a desk only within the hourly cap and what the two refusals mean; rolled out with `set-project roles` (2026-12-07: 50 rules written, each differs from its copy taken before the run by the same 15 added and 4 removed lines; the new test fails without the generator change)
- [x] 3.2 Capability guide row

## 4. After the review (2026-12-07, `set-verdict code-reviewer` on `sonnet`)

- [x] 4.1 The cap is decided again under a lock, right before the start is recorded; a two-thread test fails without the recount (B-356)
- [x] 4.2 `autostart-off` and `autostart-cap` are stored on the engagement as themselves, not as `start-refused`
- [x] 4.3 The unit tests pin the cap; the "declared mandates do not count" test creates declared desks and fails without the source filter
- [x] 4.4 The role rule and the held request's bus marker no longer say a batch is handed over "once a day": in the bounded mode it waits for a live desk
- [x] 4.6 B-357: a machine config file that cannot be read means `off` and a cap of 0, the refusal names the file (the owner's own answer, 2026-12-07 16:22: „javitsd meg"); spec scenarios, three tests, one mutation
- [ ] 4.5 Open findings of the same review: B-358 (a start that may have happened), B-359 (batched requests and the asker's bound), B-360 (the watchdog's retry), B-361 (a read-run test)
