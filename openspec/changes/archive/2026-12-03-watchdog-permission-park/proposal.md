## Why

A fleet agent held on a Claude Code permission prompt waits for a person forever, and nobody is
woken. Measured 2026-12-02/03 in a consumer project: two fleet agents sat about 26 hours each on
a permission prompt (a repository visibility change; a branch delete in a scratch clone). The
fleet API showed `state=working`, `runtime_status=waiting`, `tool=Bash`,
`tool_elapsed_seconds` 93897. The permission relay reaches the owner only while it is on and
two-way, and the session that started the agent, which can decide or chase the decision, heard
nothing.

## What Changes

- A new watchdog probe, `permission-park`: a live fleet agent whose one outstanding non-question
  tool call has been in the runtime's `waiting` status longer than a bound (default 10 min,
  `watchdog.permission_park.bound_s`) is parked.
- For each parked call, once: an addressed bus FACT to the agent's requester (`parent.seat`)
  when that seat is live, naming the agent, its project, the pending call and the minutes;
  otherwise a one-way notification through the owner's question relay.
- Only a parked call that reached nobody becomes a `warn` finding; its evidence is shape only
  (no command text).

## Capabilities

### Modified Capabilities

- `fleet-watchdog`: one more built-in probe, and the first one whose action is a notice to a
  seat rather than a dispatched finding.

## Impact

- `lib/set_orch/fleet_watchdog/probes.py` (core): the probe, its registration, seat liveness
  from `sac agents --json`, the addressed send, the relay fallback.
- `tests/unit/test_fleet_watchdog.py`: the probe's cases.
