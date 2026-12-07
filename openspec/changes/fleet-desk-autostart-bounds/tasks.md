## 1. The modes and the cap

- [x] 1.1 `autostart_mode`, `takeover_may_start`, `autostart_max_per_hour` in `lib/set_orch/fleet/desk.py`; unset and unknown words read as `bounded`
- [x] 1.2 `DeskResolver.resolve`: `off` refuses, `bounded` refuses a takeover start and a start at the cap (`autostart-cap`), an unreadable count is `unmeasured`; `on` unchanged
- [x] 1.3 The takeover watch starts and replaces only when `takeover_may_start()`
- [x] 1.4 Tests: modes, cap, window, what counts, live desk in every mode, takeover in `bounded`; with the cap check and the takeover gate disabled the new tests fail

## 2. On the owner's machine

- [x] 2.1 `fleet_desk_autostart bounded`, the dashboard service restarted, the first takeover round read: no start
- [ ] 2.2 After a working day: desk starts per hour from the agent owner's log never above the cap; no start with an `unclaimed for` line

## 3. What agents are told

- [x] 3.1 The generated project role rule ("Reaching other projects") says a request starts a desk only within the hourly cap and what the two refusals mean; rolled out with `set-project roles` (2026-12-07: 50 rules written, each differs from its copy taken before the run by the same 15 added and 4 removed lines; the new test fails without the generator change)
- [x] 3.2 Capability guide row
