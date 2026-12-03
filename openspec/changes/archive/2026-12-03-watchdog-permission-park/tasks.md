## 1. Probe (core: lib/set_orch/fleet_watchdog/probes.py)

- [x] 1.1 `probe_permission_park`: parked = `state` working + `runtime_status` waiting + `tool_elapsed_seconds` ≥ bound (`watchdog.permission_park.bound_s`, default 600)
- [x] 1.2 One notice per parked call, keyed by session and call start (±120 s), forgotten when the session leaves the fleet
- [x] 1.3 Addressed FACT to `parent.seat` when `sac agents --json` reports it `live`; else the question relay's one-way notify
- [x] 1.4 A notice that reached nobody → `warn` finding, shape-only evidence
- [x] 1.5 Register the probe (interval 300 s)

## 2. Tests (tests/unit/test_fleet_watchdog.py)

- [x] 2.1 Live requester told once per call; a new call told again
- [x] 2.2 Gone or missing requester → owner relay
- [x] 2.3 Nobody reached → finding without command text
- [x] 2.4 Non-parked shapes ignored; bound configurable
- [x] 2.5 Dry run against the live fleet API with stubbed senders (no agent parked at the time, no error); `pending_call` read on a real transcript
